"""AI through Google Gemini, with the user's own API key, and a local Ollama model as fallback.
With the ai_provider setting "local", search and answers use only Ollama and nothing is sent to Google.

Text sent to Google: paper passages (for indexing and answers), your questions and sentences,
and online abstracts. The key is read from settings or GEMINI_API_KEY and is never returned
by the API or written to a log.

When Gemini cannot answer (daily free limit used up, or Gemini errors after retries), answers and
verdicts come from Ollama on this computer, if it is running and has the model in the ollama_model setting. Embeddings
never fall back: vectors from two models cannot be mixed in one index (see ask.retrieve for the
keyword fallback used instead).
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
from pathlib import Path

import numpy as np

from config import SETTINGS
from metadata import LazyClient

# gemini-embedding-2 returns ONE combined vector for a list of texts; 001 returns one per text.
EMBED_MODEL = "gemini-embedding-001"
LLM_MODEL = "gemini-3.5-flash-lite"  # gemini-2.5-flash is closed to new keys (checked 2026-12-07)
DIM = 768  # kept from the old index layout; the model returns this size on request
EMBED_TAG = f"{EMBED_MODEL}:{DIM}"
# libraries built by the earlier all-local version store no model tag; it always used nomic-embed-text
LEGACY_LOCAL_TAG = "ollama/nomic-embed-text:768"
LOCAL_PREFIX = {"document": "search_document: ", "query": "search_query: "}  # nomic-embed-text's task prefixes
BATCH = 100
RETRY_CODES = {429, 500, 502, 503, 504}
RETRY_WAITS = (2, 5, 15, 30, 60)  # seconds; free-tier quotas reset per minute
OLLAMA_URL = "http://127.0.0.1:11434"
_http = LazyClient()  # one client for every Ollama call: building one loads the CA bundle (~0.5 s)
OLLAMA_DOWN = ('Ollama is not running and could not be started. Start Ollama, or choose Google Gemini '
               'under Settings > "AI runs on".')
_waking = threading.Lock()
_local = threading.local()  # which provider wrote the last answer on this thread

TASK = {"document": "RETRIEVAL_DOCUMENT", "query": "RETRIEVAL_QUERY"}


class AIError(RuntimeError):
    """Gemini failed after retries; the message is safe to show the user."""


class DailyLimit(AIError):
    """The free tier's daily quota is used up; retrying today is pointless."""


class NoKey(RuntimeError):
    """No Gemini key configured: AI features are unavailable until one is added."""


def local() -> bool:
    """True when search and answers run only through Ollama on this computer: nothing is sent to Google."""
    return SETTINGS.get("ai_provider") == "local"


def embed_tag() -> str:
    """Names the embedding model, stored with the index: vectors of two models must never be mixed."""
    return f"ollama/{SETTINGS.get('embed_model')}:{DIM}" if local() else EMBED_TAG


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
                preload()  # answers will come from the local model: start loading it now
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
    if local():
        return _unit(_ollama_embed(texts, kind))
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
    return _unit(out)  # reduced-size Gemini vectors are not normalised


def _unit(rows) -> np.ndarray:
    v = np.asarray(rows, dtype=np.float32)
    v /= np.linalg.norm(v, axis=1, keepdims=True) + 1e-9
    return v


# on the CPU: next to the answer model it overfilled a 4 GB GPU and made answers 8x slower until reloaded.
# Half the threads: as fast as all of them in tests, and the computer stays cool and responsive while indexing.
EMBED_OPTIONS = {"num_gpu": 0, "num_thread": max(1, (os.cpu_count() or 2) // 2)}
EMBED_BATCH = 8  # a search question waits for the batch in progress: about 4 s for 8 passages, 33 s for 64


def _ollama_embed(texts, kind):
    """Vectors from the local search model, made exactly as the earlier all-local version made them,
    so a library it indexed keeps working."""
    import httpx
    model = SETTINGS.get("embed_model")
    out = []
    for i in range(0, len(texts), EMBED_BATCH):
        batch = [LOCAL_PREFIX[kind] + t[:4000] for t in texts[i:i + EMBED_BATCH]]
        for attempt in range(2):
            try:
                r = _http.post(f"{OLLAMA_URL}/api/embed", timeout=httpx.Timeout(600, connect=5),
                               json={"model": model, "input": batch, "keep_alive": KEEP_LOADED, "options": EMBED_OPTIONS})
                r.raise_for_status()
                vecs = r.json()["embeddings"]
                break
            except httpx.ConnectError:
                if attempt or not wake_ollama():
                    raise AIError(OLLAMA_DOWN) from None
            except Exception as e:
                raise AIError(f"The local search model ({model}) failed: {e}") from None
        if len(vecs) != len(batch) or any(len(x) != DIM for x in vecs):  # would attach wrong vectors to passages
            raise AIError(f"The local search model ({model}) must return {len(batch)} vectors of size {DIM}.")
        out.extend(vecs)
    return out


def _gemini(system, user, max_tokens, schema=None):
    from google.genai import types
    client = _client()
    extra = {"response_mime_type": "application/json", "response_json_schema": schema} if schema else {}
    config = types.GenerateContentConfig(system_instruction=system, temperature=0,
                                         max_output_tokens=max(max_tokens, 256) * 4, **extra)
    r = _with_retry(lambda: client.models.generate_content(model=LLM_MODEL, contents=user, config=config))
    return r.text or ""


def _ollama_answers() -> bool:
    try:
        return _http.get(f"{OLLAMA_URL}/api/version", timeout=1).status_code == 200
    except Exception:
        return False


def wake_ollama() -> bool:
    """Start Ollama when it is installed but not running (quit from its tray icon, or crashed).
    True once it answers; it takes a few seconds."""
    with _waking:  # a search and an answer may both find it down: start it once
        if _ollama_answers():
            return True
        app = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama app.exe"
        cli = shutil.which("ollama")
        cmd = [str(app)] if app.exists() else [cli, "serve"] if cli else None
        if not cmd:
            return False
        # another program's ggml DLLs on PATH (e.g. whisper.cpp) load instead of Ollama's own and hide the GPU
        path = os.pathsep.join(p for p in os.environ.get("PATH", "").split(os.pathsep)
                               if not (p and any(Path(p).glob("ggml*.dll"))))
        subprocess.Popen(cmd, env={**os.environ, "PATH": path},
                         creationflags=0x08000000 | 0x00000008)  # no window, detached
        for _ in range(60):
            time.sleep(0.5)
            if _ollama_answers():
                return True
        return False


def ollama_model():
    """The fallback model's name if Ollama is running and has it, else None. Never raises."""
    name = (SETTINGS.get("ollama_model") or "").strip()
    if not SETTINGS.get("ollama_fallback") or not name:
        return None
    try:
        tags = _http.get(f"{OLLAMA_URL}/api/tags", timeout=2).json().get("models", [])
    except Exception:
        return None
    have = {m.get("name") for m in tags} | {m.get("model") for m in tags}
    return name if (name in have or f"{name}:latest" in have) else None


KEEP_LOADED = "30m"  # a cold load costs 10-17 s; keep the model in memory between questions
ALL_ON_GPU = {"num_gpu": 99}  # Ollama's default split left 26% on the CPU: about 3x slower on an Intel Arc A370M
# preload and answers must load the model with the same settings, or Ollama reloads it for every question
LOAD_OPTIONS = {"num_ctx": 8192, **ALL_ON_GPU}
_preloading = threading.Lock()


def preload():
    """Load the fallback model in the background so the first local answer does not wait for it."""
    def run():
        with _preloading:
            model = ollama_model()
            if model:
                try:
                    _http.post(f"{OLLAMA_URL}/api/generate", timeout=120,
                               json={"model": model, "keep_alive": KEEP_LOADED, "options": LOAD_OPTIONS})
                except Exception:
                    pass  # the real request will load it, or report the error
    if not _preloading.locked():
        threading.Thread(target=run, daemon=True).start()


def _ollama_stream(model, system, user, max_tokens, schema=None):
    """Yield the local model's answer piece by piece."""
    body = {"model": model, "stream": True, "think": False, "keep_alive": KEEP_LOADED,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "options": {"temperature": 0, "num_predict": max(max_tokens, 256) * 2, **LOAD_OPTIONS}}
    if schema:
        body["format"] = schema  # Ollama constrains the output to this JSON schema
    import httpx
    tries, woken = [ALL_ON_GPU, {}], False  # whole model on the GPU; if that fails (too little GPU memory), Ollama's own split
    while tries:
        gpu = tries[0]
        body["options"].update(gpu)
        started = False
        try:  # loading takes 10-20 s; a long answer on a CPU up to a few minutes
            with _http.stream("POST", f"{OLLAMA_URL}/api/chat", json=body, timeout=300) as r:
                r.raise_for_status()
                for line in r.iter_lines():
                    d = json.loads(line) if line else {}
                    if d.get("error"):
                        raise RuntimeError(d["error"])
                    piece = (d.get("message") or {}).get("content", "")
                    if piece:
                        started = True
                        yield piece
            return
        except httpx.ConnectError:
            if started or woken or not wake_ollama():
                raise AIError(OLLAMA_DOWN) from None
            woken = True  # Ollama is up now: the same request again
        except Exception as e:
            if started or not gpu:  # half an answer cannot be retried cleanly
                raise AIError(f"The local model ({model}) failed: {e}") from None
            body["options"].pop("num_gpu", None)
            tries.pop(0)


def _ollama(model, system, user, max_tokens, schema=None):
    return "".join(_ollama_stream(model, system, user, max_tokens, schema))


def _stream(system, user, max_tokens, schema=None, meta=None):
    """Gemini first (whole answer at once); the local Ollama model, streamed, when Gemini is out of quota or failing.
    meta["provider"] is set to the model that answers."""
    meta = {} if meta is None else meta
    if local():  # never Gemini
        model = (SETTINGS.get("ollama_model") or "").strip()
        meta["provider"] = model  # no "(local)" mark: that tells the user Gemini ran out
        yield from _ollama_stream(model, system, user, max_tokens, schema)
        return
    try:
        text = _gemini(system, user, max_tokens, schema)
        meta["provider"] = LLM_MODEL
    except AIError:  # includes DailyLimit; a missing or rejected key (NoKey) is the user's to fix
        model = ollama_model()
        if not model:
            raise
        meta["provider"] = f"{model} (local)"
        yield from _ollama_stream(model, system, user, max_tokens, schema)
        return
    yield text


def _generate(system, user, max_tokens, schema=None):
    meta = {}
    text = "".join(_stream(system, user, max_tokens, schema, meta))
    _local.provider = meta.get("provider", LLM_MODEL)
    return text


def chat_stream(system: str, user: str, max_tokens=600, meta=None):
    """Like chat_text, but yields the answer as it is written (local model only; Gemini arrives whole)."""
    return _stream(system, user, max_tokens, None, meta)


def last_provider() -> str:
    """Model that wrote the most recent answer on this thread."""
    return getattr(_local, "provider", LLM_MODEL)


def chat_json(system: str, user: str, schema: dict, max_tokens=300) -> dict:
    text = _generate(system, user, max_tokens, schema)
    if not text:
        raise RuntimeError("The model returned no answer (possibly blocked by its safety filter).")
    return json.loads(text)


def chat_text(system: str, user: str, max_tokens=600) -> str:
    return _generate(system, user, max_tokens).strip()


def health() -> dict:
    """Cheap check for the status bar: no network call."""
    if local():
        return {"ok": True, "key_set": bool(api_key()), "provider": "local", "model": SETTINGS.get("ollama_model"),
                "fallback": None}
    return {"ok": bool(api_key()), "provider": "gemini", "key_set": bool(api_key()), "model": LLM_MODEL,
            "fallback": SETTINGS.get("ollama_model") if SETTINGS.get("ollama_fallback") else None}
