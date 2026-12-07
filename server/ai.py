"""AI through Google Gemini, with the user's own API key.

Text sent to Google: paper passages (for indexing and answers), your questions and sentences,
and online abstracts. The key is read from settings or GEMINI_API_KEY and is never returned
by the API or written to a log.
"""
import json
import os
import re
import threading
import time

import numpy as np

from config import SETTINGS

# gemini-embedding-2 returns ONE combined vector for a list of texts; 001 returns one per text.
EMBED_MODEL = "gemini-embedding-001"
LLM_MODEL = "gemini-3.5-flash-lite"  # gemini-2.5-flash is closed to new keys (checked 2026-12-07)
DIM = 768  # kept from the old index layout; the model returns this size on request
EMBED_TAG = f"{EMBED_MODEL}:{DIM}"
BATCH = 100
RETRY_CODES = {429, 500, 502, 503, 504}
RETRY_WAITS = (2, 5, 15, 30, 60)  # seconds; free-tier quotas reset per minute

TASK = {"document": "RETRIEVAL_DOCUMENT", "query": "RETRIEVAL_QUERY"}


class AIError(RuntimeError):
    """Gemini failed after retries; the message is safe to show the user."""


class DailyLimit(AIError):
    """The free tier's daily quota is used up; retrying today is pointless."""


class NoKey(RuntimeError):
    """No Gemini key configured: AI features are unavailable until one is added."""


def api_key() -> str:
    return (SETTINGS.get("gemini_api_key") or os.environ.get("GEMINI_API_KEY") or "").strip()


_lock = threading.Lock()
_cached = (None, None)  # (key, client): a new client when the key changes


def _client():
    global _cached
    key = api_key()
    if not key:
        raise NoKey("Add your Gemini API key in Settings.")
    with _lock:
        if _cached[0] != key:
            from google import genai
            # timeout in ms: a stalled connection must fail instead of hanging forever
            _cached = (key, genai.Client(api_key=key, http_options=genai.types.HttpOptions(timeout=120_000)))
        return _cached[1]


_HINT = re.compile(r"retry(?:Delay'?:\s*'| in )([\d.]+)s", re.I)


def _with_retry(call, sleep=time.sleep):
    """Run call(); on rate limits or server errors wait and try again, then give up with a clear error."""
    from google.genai import errors
    for wait in (*RETRY_WAITS, None):
        try:
            return call()
        except errors.APIError as e:
            if e.code == 429 and re.search(r"per ?day", str(e), re.I):
                raise DailyLimit("Gemini's free daily limit is used up. Try again tomorrow, or use a key with billing enabled.") from None
            if e.code not in RETRY_CODES or wait is None:
                if e.code in (400, 401, 403) and "key" in str(e).lower():
                    raise NoKey("Gemini rejected the API key. Check it in Settings.") from None
                raise AIError(f"Gemini error {e.code}: {e.message or e.status}") from None
            hint = _HINT.search(str(e))  # Gemini says when the per-minute quota frees up
            # cap the hint: a daily-quota hint can be hours long; better to fail with a clear error
            sleep(min(max(wait, float(hint.group(1)) + 1), 90) if hint else wait)


def embed(texts, kind="document") -> np.ndarray:
    """Unit-length float32 vectors, shape (len(texts), DIM)."""
    if not len(texts):
        return np.zeros((0, DIM), dtype=np.float32)
    from google.genai import types
    client = _client()
    config = types.EmbedContentConfig(task_type=TASK[kind], output_dimensionality=DIM)
    out = []
    for i in range(0, len(texts), BATCH):
        batch = [t[:6000] or " " for t in texts[i:i + BATCH]]  # 2048-token input limit; empty strings are rejected
        r = _with_retry(lambda: client.models.embed_content(model=EMBED_MODEL, contents=batch, config=config))
        if len(r.embeddings) != len(batch):  # a mismatch would attach vectors to the wrong passages
            raise RuntimeError(f"Gemini returned {len(r.embeddings)} vectors for {len(batch)} texts")
        out.extend(e.values for e in r.embeddings)
    v = np.asarray(out, dtype=np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9  # reduced-size Gemini vectors are not normalised
    return v


def _generate(system, user, max_tokens, **extra):
    from google.genai import types
    client = _client()
    config = types.GenerateContentConfig(system_instruction=system, temperature=0,
                                         max_output_tokens=max(max_tokens, 256) * 4, **extra)
    r = _with_retry(lambda: client.models.generate_content(model=LLM_MODEL, contents=user, config=config))
    return r.text or ""


def chat_json(system: str, user: str, schema: dict, max_tokens=300) -> dict:
    text = _generate(system, user, max_tokens, response_mime_type="application/json", response_json_schema=schema)
    if not text:
        raise RuntimeError("Gemini returned no answer (possibly blocked by its safety filter).")
    return json.loads(text)


def chat_text(system: str, user: str, max_tokens=600) -> str:
    return _generate(system, user, max_tokens).strip()


def health() -> dict:
    """Cheap check for the status bar: no network call."""
    return {"ok": bool(api_key()), "key_set": bool(api_key()), "model": LLM_MODEL}
