"""Answer a question from retrieved passages, with paper + page citations."""
import re
from functools import lru_cache

from rag import index

LLM_MODEL = "gemini-3.5-flash-lite"  # gemini-2.5-flash is closed to new keys; 3.8-flash often returns 503
NOT_FOUND = "The indexed papers do not answer this question."

PROMPT = """You answer questions about research papers on MXene gas sensing.
Use ONLY the numbered passages below. After every sentence, cite the passages it
relies on with their labels in square brackets, like [S2] or [S1, S3].
If the passages do not contain the answer, reply exactly: {not_found}
Be concise and precise; keep numbers and units as written.
Write plain text only: no Markdown, no LaTeX (write Ti3C2Tx, not a dollar-sign formula).

Passages:
{passages}

Question: {question}
Answer:"""

# [S1] labels, not [1]: papers have their own [12]-style reference numbers
MARKER = re.compile(r"\s*\[(S\d+(?:\s*,\s*S?\d+)*)\]")


@lru_cache(maxsize=1)
def _load(stamp):
    return index.load()


def _store():
    """Index and chunks; reloaded when build_index.py rewrites the files."""
    try:
        stamp = (index.DATA_DIR / "chunks.json").stat().st_mtime_ns
    except FileNotFoundError:
        stamp = None  # index.load() raises the helpful error
    return _load(stamp)


def retrieve(question, k=5):
    built, chunks = _store()
    return index.search(built, chunks, question, k)


def cite(text, sources):
    """Replace [Sn] markers with [paper, p. X]; drop numbers that match no passage.

    Returns (text, used) where used lists the sources actually cited, in order.
    """
    used = []

    def swap(match):
        labels = []
        for n in map(int, re.findall(r"\d+", match.group(1))):
            if 1 <= n <= len(sources):
                src = sources[n - 1]
                label = f"{src['paper']}, p. {src['page']}"
                if label not in labels:
                    labels.append(label)
                if src not in used:
                    used.append(src)
        return f" [{'; '.join(labels)}]" if labels else ""

    return MARKER.sub(swap, text).strip(), used


@lru_cache(maxsize=1)
def _client():
    from google import genai
    return genai.Client()  # reads GEMINI_API_KEY from the environment


def _gemini(prompt):
    from google.genai import types
    reply = _client().models.generate_content(
        model=LLM_MODEL, contents=prompt, config=types.GenerateContentConfig(temperature=0))
    return reply.text or ""


def answer(question, k=5, generate=None):
    """Return {'answer', 'cited', 'sources'}; generate(prompt) -> str is injectable for tests."""
    question = question.strip()
    if not question:
        raise ValueError("Question is empty.")
    sources = retrieve(question, k)
    passages = "\n\n".join(
        f"[S{n}] ({s['paper']}, page {s['page']})\n{s['text']}" for n, s in enumerate(sources, 1))
    prompt = PROMPT.format(not_found=NOT_FOUND, passages=passages, question=question)
    if generate is None:
        generate = _gemini
    raw = generate(prompt).strip()
    if not raw or raw.startswith(NOT_FOUND.rstrip(".")):
        return {"answer": NOT_FOUND, "cited": [], "sources": sources}
    text, cited = cite(raw, sources)
    if not cited:  # every answer must cite a retrieved passage
        return {"answer": NOT_FOUND, "cited": [], "sources": sources}
    return {"answer": text, "cited": cited, "sources": sources}
