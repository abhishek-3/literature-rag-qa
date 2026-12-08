"""Matching + verdicts. Embeddings and the LLM come from Gemini (see ai.py); search and ranking run locally."""
import re

import numpy as np

import db
import ai
import textutil
from config import SETTINGS
from index import INDEX

# Calibrated on nomic-embed-text query->document cosine:
# unrelated ~0.44, same field ~0.55, same topic ~0.74, paraphrase ~0.88, verbatim ~0.96
_CAL_X = [0.60, 0.76, 0.88, 0.96]
_CAL_Y = [0.0, 50.0, 85.0, 100.0]


def sim_pct(cos: float) -> float:
    return float(round(np.interp(cos, _CAL_X, _CAL_Y), 1))


# ---------------------------------------------------------------- needs citation
OWN_WORK = re.compile(r"\b(in this (work|study|thesis|chapter|paper)|we (found|observe|observed|show|propose|report|obtained|calculated|computed)|our (results|calculations|model|findings|device|sensor)|this thesis|present work|herein)\b", re.I)
CLAIM_CUES = re.compile(r"\b(has been|have been|was|were) (reported|shown|demonstrated|found|observed|proposed|studied|investigated)|\b(previous|prior|earlier|recent) (studies|work|reports|research)|\bit is (well )?known\b|\bstudies (show|suggest|indicate)|\bwidely (used|reported|studied)|\bis defined as\b|\bfirst (discovered|synthesized|reported)|\baccording to\b", re.I)
NUMBER = re.compile(r"\d+(\.\d+)?\s?(%|ppm|ppb|eV|K|°C|nm|mV|V|s|ms|Ω|ohm|cm|m2/g|m²/g|meV|Å)", re.I)


def needs_citation_heuristic(text: str) -> dict:
    if OWN_WORK.search(text):
        return {"needs_citation": False, "claim_type": "own result / own method",
                "reason": "Describes your own work; cite only if you compare with or reuse others' methods."}
    if CLAIM_CUES.search(text):
        return {"needs_citation": True, "claim_type": "reported prior work",
                "reason": "Refers to findings reported by others."}
    if NUMBER.search(text):
        return {"needs_citation": True, "claim_type": "specific number / data",
                "reason": "Contains specific values that a reader will want to verify."}
    return {"needs_citation": True, "claim_type": "factual statement",
            "reason": "Factual/background statement; usually needs a source unless it is common knowledge."}


def _about() -> str:
    hint = SETTINGS["field_hint"].strip()
    return f" on {hint}" if hint else ""


NC_SCHEMA = {
    "type": "object",
    "properties": {
        "needs_citation": {"type": "boolean"},
        "claim_type": {"type": "string", "enum": [
            "background fact", "specific number / data", "definition", "reported prior work",
            "method or model from prior work", "own result / own method", "common knowledge",
            "transition / opinion"]},
        "reason": {"type": "string"},
    },
    "required": ["needs_citation", "claim_type", "reason"],
}


def needs_citation(text: str) -> dict:
    h = needs_citation_heuristic(text)
    h["source"] = "rules"
    if not SETTINGS["use_llm"]:
        return h
    try:
        sysmsg = ("You are an academic writing advisor" + _about() + ". "
                  "Decide if the passage needs a citation. Rules: claims about others' findings, specific numbers "
                  "taken from literature, definitions, established methods/functionals/models (e.g. PBE, HSE06, "
                  "NEGF formalism, DFT-D3, a named ML algorithm) and non-obvious background facts NEED a citation. "
                  "The author's own results, own analysis, transitions and common textbook knowledge do NOT. "
                  "Reason must be one short sentence.")
        r = ai.chat_json(sysmsg, f"PASSAGE:\n{text}", NC_SCHEMA, max_tokens=120)
        r["source"] = "AI"
        return r
    except Exception as e:
        h["llm_error"] = str(e)
        return h


# ---------------------------------------------------------------- local library search
_COMMON = set("""does this that these those with what which when where while from into have were been their there
they them then than also such about only very both each more most other""".split())  # match nearly every passage


def _fts_query(text):
    # longer words match by their start, so "compare" also finds "compared" and "studies" finds "studied";
    # common words are left out: they rank nothing and made the search 2-4 times slower
    ws = [w for w in textutil.words(text) if len(w) > 3 and w not in _COMMON][:24]
    return " OR ".join(f'"{w[:max(5, len(w) - 3)]}"*' if len(w) > 5 else f'"{w}"' for w in ws)


RRF_K = 60  # reciprocal rank fusion constant: a passage near the top of either list beats one in the middle of both


def candidates(text: str, qv, max_docs=8, allowed=None, per_doc=2):
    """Best per_doc chunks per document by vector + keyword match. Returns (ranked, rows):
    ranked = [(doc_id, [(chunk_id, cosine, fused), ...]), ...] best document first, chunks best first;
    rows = chunk rows by id. Order comes from fusing the meaning rank and the keyword rank, so a passage that
    shares the question's words is not lost behind passages that only sound alike.
    qv=None (no query vector, e.g. embedding quota used up): keyword match only, cosine replaced by 1/(1+rank)."""
    hits = [] if qv is None else INDEX.search(qv, k=80, allowed=allowed)
    cand = {cid: [did, s, 1.0 / (RRF_K + i)] for i, (cid, did, s) in enumerate(hits)}
    try:
        fq = _fts_query(text)
        if fq:
            # within some papers: give the index their passage ids, 5-8x faster than filtering the whole library's matches
            only = "" if allowed is None else (" AND f.rowid IN (SELECT id FROM chunks WHERE doc_id IN "
                                               f"({','.join('?' * len(allowed))}))")
            for i, r in enumerate(db.q("SELECT c.id, c.doc_id FROM chunks_fts f JOIN chunks c ON c.id=f.rowid "
                                       "JOIN documents d ON d.id=c.doc_id WHERE chunks_fts MATCH ? AND d.status='ready'"
                                       f"{only} ORDER BY bm25(chunks_fts) LIMIT 40", (fq, *(allowed or ())))):
                c = cand.setdefault(r["id"], [r["doc_id"], None if qv is not None else 1.0 / (1 + i), 0.0])
                c[2] += 1.0 / (RRF_K + i)
    except Exception:
        pass
    if not cand:
        return [], {}
    rows = {r["id"]: r for r in db.q(
        f"SELECT id, doc_id, page, text, emb FROM chunks WHERE id IN ({','.join('?' * len(cand))})", tuple(cand))}
    for cid, c in cand.items():
        if c[1] is None and cid in rows:
            c[1] = float(np.frombuffer(rows[cid]["emb"], dtype=np.float32) @ qv)
    # best per_doc chunks per document; a passage seen already (the same paper added twice) is skipped,
    # or its copies fill every slot
    best, seen = {}, set()
    for cid, (did, s, f) in sorted(cand.items(), key=lambda kv: -kv[1][2]):
        text = rows[cid]["text"] if cid in rows else None
        if text is not None:
            if text in seen:
                continue
            seen.add(text)
        best.setdefault(did, [])
        if len(best[did]) < per_doc:
            best[did].append((cid, s, f))
    return sorted(best.items(), key=lambda kv: -kv[1][0][2])[:max_docs * 2], rows


def local_search(text: str, max_docs=8, allowed=None):
    """allowed: optional set of doc ids (e.g. one collection) to search within."""
    try:
        qv = ai.embed([text], "query")[0]
    except ai.AIError:  # Gemini out (e.g. daily limit): find by shared words, like Ask does
        qv = None
    ranked, rows = candidates(text, qv, max_docs, allowed)
    if not ranked:
        return []

    # sentence-level evidence: embed sentences of the top chunks in one batch
    sent_rows = []
    for did, lst in ranked:
        for cid, _, _ in lst:
            for sent in textutil.split_sentences(rows[cid]["text"]):
                if len(sent) > 25:
                    sent_rows.append((did, cid, sent))
    sv = None
    if qv is not None and sent_rows:
        try:
            sv = ai.embed([s for _, _, s in sent_rows], "document")
        except ai.AIError:
            qv = None
    qwords = {w for w in textutil.words(text) if len(w) > 3}
    best = {}
    for i, (did, cid, sent) in enumerate(sent_rows):
        verb = textutil.verbatim_ratio(text, sent)
        if qv is not None:
            cos = float(sv[i] @ qv)
            # verbatim overlap lifts the score along the calibrated scale (0% at its floor, 100% at its top)
            score = max(cos, _CAL_X[0] + (_CAL_X[-1] - _CAL_X[0]) * verb / 100) if verb >= 50 else cos
            pct = None
        else:  # keyword mode: share of the sentence's content words found in the passage sentence
            cos = None
            shared = qwords & set(textutil.words(sent))
            pct = round(max(100.0 * len(shared) / max(len(qwords), 1), verb), 1)
            score = pct
        if did not in best or score > best[did]["_score"]:
            best[did] = {"_score": score, "pct": pct, "chunk_id": cid, "sentence": sent, "verbatim": verb}

    out = []
    for did, b in best.items():
        doc = db.get_doc(did)
        if not doc:
            continue
        ch = rows[b["chunk_id"]]
        out.append({
            "kind": "library",
            "doc": public_doc(doc),
            "chunk_id": b["chunk_id"],
            "page": ch["page"],
            "evidence": b["sentence"],
            "context": ch["text"],
            "similarity": b["pct"] if b["pct"] is not None else sim_pct(b["_score"]),
            "match": "keywords" if b["pct"] is not None else "meaning",
            "verbatim": b["verbatim"],
        })
    out.sort(key=lambda r: -r["similarity"])
    return out[:max_docs]


def public_doc(d: dict) -> dict:
    keys = ["id", "key", "title", "authors", "year", "journal", "journal_abbrev", "volume", "issue", "pages",
            "doi", "url", "doc_type", "has_pdf", "retracted", "path", "publisher"]
    return {k: d.get(k) for k in keys}


# ---------------------------------------------------------------- support verdict
JUDGE_SCHEMA = {
    "type": "object",
    "properties": {
        "verdict": {"type": "string", "enum": ["supports", "partially supports", "contradicts", "unrelated"]},
        "support_score": {"type": "integer", "minimum": 0, "maximum": 100},
        "evidence": {"type": "string"},
        "note": {"type": "string"},
        "likely_in_full_text": {"type": "boolean"},
    },
    "required": ["verdict", "support_score", "evidence", "note", "likely_in_full_text"],
}


def judge(claim: str, source_text: str, title: str = "", is_abstract=False, similarity: float = 0.0,
          fallback_evidence: str = "") -> dict:
    sysmsg = ("You check citations for a research text" + _about() + ". "
              "Decide whether the SOURCE backs up the CLAIM so it can be cited for it. "
              "'supports' = the source states the same finding/fact. 'partially supports' = the source backs part "
              "of the claim or a closely related point. 'contradicts' = ONLY when the source explicitly states "
              "the opposite about the SAME material/property. 'unrelated' = the source is about something else, a "
              "different material or gas, or simply does not address the claim. Do not invent details that are "
              "not in the CLAIM. Be strict about materials (e.g. Ti3C2Tx vs V2CTx), gases (NO2 vs NH3), "
              "methods and numbers. support_score: 0-100 how safely the claim can cite this source. "
              "evidence: copy the single most relevant sentence EXACTLY from SOURCE. note: max 20 words.")
    if is_abstract:
        sysmsg += (" The SOURCE is only an ABSTRACT of a paper whose full text is not available. Set "
                   "likely_in_full_text=true if the full paper probably contains a passage supporting the claim.")
    user = f"CLAIM:\n{claim}\n\nSOURCE ({title}):\n{source_text[:3500]}"
    r = ai.chat_json(sysmsg, user, JUDGE_SCHEMA, max_tokens=220)
    # never trust an LLM quote blindly: snap to a real sentence in the source
    ev = (r.get("evidence") or "").strip()
    if ev and ev not in source_text:
        snap, ratio = textutil.best_fuzzy_sentence(ev, source_text)
        ev = snap if (snap and ratio > 0.6) else ""
    r["evidence"] = ev or fallback_evidence
    s = int(r.get("support_score", 0))
    v = r.get("verdict", "unrelated")
    if v in ("contradicts", "unrelated"):
        usable = 0.0
    else:
        usable = 0.6 * s + 0.4 * similarity
        if v == "partially supports":
            usable = min(usable, 80.0)
    r["usable"] = round(usable, 1)
    return r


def judge_chunk(claim: str, chunk_id: int, similarity: float, evidence: str):
    ch = db.q("SELECT c.text, c.page, c.doc_id FROM chunks c WHERE c.id=?", (chunk_id,), one=True)
    if not ch:
        return {"error": "chunk not found"}
    doc = db.get_doc(ch["doc_id"])
    # widen context with neighbouring chunks for a fairer judgement
    nb = db.q("SELECT text FROM chunks WHERE doc_id=? AND id BETWEEN ? AND ? ORDER BY id",
              (ch["doc_id"], chunk_id - 1, chunk_id + 1))
    ctx = " ".join(r["text"] for r in nb)
    return judge(claim, ctx, title=f"{doc.get('title')} ({doc.get('year')})", similarity=similarity,
                 fallback_evidence=evidence)
