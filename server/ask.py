"""Ask a question about your library: answer from retrieved passages, cited as paper + page."""
import re

import ai
import db
import engine

NOT_FOUND = "Your library does not answer this question."
PAPER_NOT_FOUND = "This paper does not answer this question."  # shown when asking about one paper
HISTORY_TURNS = 4  # earlier questions and answers kept for follow-ups
OPENING_CHARS = 2500  # a paper's opening passages sent with every question about that paper

SYSTEM = """You answer questions about research papers using ONLY the numbered passages given.
After every sentence, cite the passages it relies on with their labels in square brackets, like [S2] or [S1, S3].
If the passages contain relevant information, answer from it, even if only part of the question is covered.
Only if they contain nothing relevant to the question, reply exactly: """ + NOT_FOUND + """
Be concise and precise; keep numbers and units as written.
Write plain text only: no Markdown, no LaTeX."""

# [S1] labels, not [1]: papers have their own [12]-style reference numbers
CITED = re.compile(r"\s*\[[^\[\]]*\bp\. \d+[^\[\]]*\]")  # a finished answer's [ref, p. X] citation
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


def retrieve(question, k=6, allowed=None, one_paper=False):
    """Top k passages, best first: at most 2 per paper, or up to k from one paper when one_paper (allowed then
    holds that paper only). Then its opening passages (title, abstract) come first, on top of the k, so overview
    questions ("what is the main finding?") find them even when no passage shares the question's words."""
    try:
        qv = ai.embed([question], "query")[0]
    except ai.AIError:  # Gemini embedding quota used up: keyword search still finds passages
        qv = None
    one = one_paper and allowed is not None and len(allowed) == 1  # not a one-paper collection in the Ask tab
    ranked, rows = engine.candidates(question, qv, max_docs=k, allowed=allowed, per_doc=k if one else 2)
    scored = [(s, cid, did) for _, cid, s, did in
              sorted(((f, cid, s, did) for did, lst in ranked for cid, s, f in lst), reverse=True)]
    if one:
        (did,) = allowed
        head, size = [], 0
        # the abstract is about the first OPENING_CHARS characters, however finely the paper was cut into passages
        for r in db.q("SELECT id, doc_id, page, text FROM chunks WHERE doc_id=? ORDER BY id LIMIT 8", (did,)):
            if size >= OPENING_CHARS:
                break
            head.append(r)
            size += len(r["text"])
        rows.update({r["id"]: r for r in head})
        ids = {r["id"] for r in head}
        scored = [(None, r["id"], did) for r in head] + [x for x in scored if x[1] not in ids]
        k += len(head)
    scored = scored[:k]
    out, docs = [], {}
    for s, cid, did in scored:
        if did not in docs:
            docs[did] = db.get_doc(did)
        if not docs[did]:
            continue
        out.append({"doc": engine.public_doc(docs[did]), "ref": short_ref(docs[did]), "chunk_id": cid,
                    "page": rows[cid]["page"], "text": rows[cid]["text"],
                    "similarity": engine.sim_pct(s) if qv is not None and s is not None else None,
                    "match": "opening" if s is None else "meaning" if qv is not None else "keywords"})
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


def ask_stream(question, allowed=None, k=6, history=(), one_paper=False):
    """Events: {"type": "sources"}, then {"type": "delta", "text"} pieces as the model writes (raw [Sn] markers),
    {"type": "reset"} before a retry, and last {"type": "done", "answer", "cited", "sources", "model"}.
    The final answer is checked and cited; it replaces the streamed text. allowed: optional set of doc ids.
    history: earlier (question, answer) pairs, oldest first, so a follow-up like "and at 80%?" is understood."""
    question = (question or "").strip()
    if not question:
        raise ValueError("Question is empty.")
    history = list(history)[-HISTORY_TURNS:]
    # a follow-up often names nothing itself: search with the previous question too
    sources = retrieve(f"{history[-1][0]} {question}" if history else question, k, allowed, one_paper)
    yield {"type": "sources", "sources": sources}
    not_found = PAPER_NOT_FOUND if one_paper else NOT_FOUND
    refused = {"type": "done", "answer": not_found, "cited": [], "sources": sources}
    if not sources:
        yield refused
        return
    passages = "\n\n".join(f"[S{n}] ({s['ref']}, page {s['page']})\n{s['text']}" for n, s in enumerate(sources, 1))
    prompt = f"Passages:\n{passages}\n\nQuestion: {question}"
    if history:
        # drop earlier answers' "[Smith 2020, p. 3]" citations, or the model copies them instead of [Sn] labels
        earlier = "\n".join(f"Q: {q}\nA: {CITED.sub('', a)}" for q, a in history)
        prompt = ("Earlier in this conversation (use it only to understand what the question refers to; "
                  f"take every fact from the passages):\n{earlier}\n\n{prompt}")
    meta = {}
    for attempt in range(2):  # models sometimes refuse a question the passages answer, even at temperature 0: one retry
        if attempt:
            yield {"type": "reset"}
        raw = ""
        for piece in ai.chat_stream(SYSTEM, prompt, max_tokens=800, meta=meta):
            raw += piece
            yield {"type": "delta", "text": piece}
        raw = raw.strip()
        if raw and not raw.startswith(NOT_FOUND.rstrip(".")):
            break
    else:
        yield refused
        return
    text, cited = cite(raw, sources)
    if not cited:  # every answer must cite a retrieved passage
        yield refused
        return
    yield {"type": "done", "answer": text, "cited": cited, "sources": sources, "model": meta.get("provider")}


def ask(question, allowed=None, k=6, history=(), one_paper=False):
    """{'answer', 'cited', 'sources', 'model'}: ask_stream's final result."""
    for ev in ask_stream(question, allowed, k, history, one_paper):
        pass
    return {key: v for key, v in ev.items() if key != "type"}
