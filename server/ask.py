"""Ask a question about your library: answer from retrieved passages, cited as paper + page."""
import re

import ai
import db
import engine

NOT_FOUND = "Your library does not answer this question."

SYSTEM = """You answer questions about research papers using ONLY the numbered passages given.
After every sentence, cite the passages it relies on with their labels in square brackets, like [S2] or [S1, S3].
If the passages contain relevant information, answer from it, even if only part of the question is covered.
Only if they contain nothing relevant to the question, reply exactly: """ + NOT_FOUND + """
Be concise and precise; keep numbers and units as written.
Write plain text only: no Markdown, no LaTeX."""

# [S1] labels, not [1]: papers have their own [12]-style reference numbers
MARKER = re.compile(r"\s*\[(S\d+(?:\s*,\s*S?\d+)*)\]")


def short_ref(doc) -> str:
    """'Smith et al. 2021', or the start of the title when authors are unknown."""
    a = doc.get("authors") or []
    if a:
        first = a[0].get("family") or a[0].get("literal") or ""
        name = first + (" et al." if len(a) > 2 else f" & {a[1].get('family', '')}" if len(a) == 2 else "")
    else:
        name = (doc.get("title") or "Untitled")[:60]
    return f"{name} {doc['year']}" if doc.get("year") else name


def retrieve(question, k=6, allowed=None):
    """Top k passages, at most 2 per paper, best first."""
    try:
        qv = ai.embed([question], "query")[0]
    except ai.AIError:  # Gemini embedding quota used up: keyword search still finds passages
        qv = None
    ranked, rows = engine.candidates(question, qv, max_docs=k, allowed=allowed)
    scored = sorted(((s, cid, did) for did, lst in ranked for cid, s in lst), reverse=True)[:k]
    out, docs = [], {}
    for s, cid, did in scored:
        if did not in docs:
            docs[did] = db.get_doc(did)
        if not docs[did]:
            continue
        out.append({"doc": engine.public_doc(docs[did]), "ref": short_ref(docs[did]), "chunk_id": cid,
                    "page": rows[cid]["page"], "text": rows[cid]["text"],
                    "similarity": engine.sim_pct(s) if qv is not None else None, "match": "meaning" if qv is not None else "keywords"})
    return out


def cite(text, sources):
    """Replace [Sn] markers with [ref, p. X]; drop numbers that match no passage.
    Returns (text, used) where used lists the sources actually cited, in order."""
    used = []

    def swap(match):
        labels = []
        for n in map(int, re.findall(r"\d+", match.group(1))):
            if 1 <= n <= len(sources):
                src = sources[n - 1]
                label = f"{src['ref']}, p. {src['page']}"
                if label not in labels:
                    labels.append(label)
                if src not in used:
                    used.append(src)
        return f" [{'; '.join(labels)}]" if labels else ""

    return MARKER.sub(swap, text).strip(), used


def ask(question, allowed=None, k=6):
    """{'answer', 'cited', 'sources'}. allowed: optional set of doc ids (one collection)."""
    question = (question or "").strip()
    if not question:
        raise ValueError("Question is empty.")
    sources = retrieve(question, k, allowed)
    if not sources:
        return {"answer": NOT_FOUND, "cited": [], "sources": []}
    passages = "\n\n".join(f"[S{n}] ({s['ref']}, page {s['page']})\n{s['text']}" for n, s in enumerate(sources, 1))
    prompt = f"Passages:\n{passages}\n\nQuestion: {question}"
    for _ in range(2):  # Gemini sometimes refuses a question the passages answer, even at temperature 0: one retry
        raw = ai.chat_text(SYSTEM, prompt, max_tokens=800)
        if raw and not raw.startswith(NOT_FOUND.rstrip(".")):
            break
    else:
        return {"answer": NOT_FOUND, "cited": [], "sources": sources}
    text, cited = cite(raw, sources)
    if not cited:  # every answer must cite a retrieved passage
        return {"answer": NOT_FOUND, "cited": [], "sources": sources}
    return {"answer": text, "cited": cited, "sources": sources, "model": ai.last_provider()}
