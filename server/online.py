"""Free scholarly databases (OpenAlex, Semantic Scholar, arXiv).
PRIVACY: only a short keyword query (which you see and can edit) is sent. These databases never see your sentence;
abstracts are downloaded and compared with it using Gemini embeddings."""
import re
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor

import httpx

import db
import engine
import ai
import textutil
from config import SETTINGS
from metadata import UA, LazyClient, clean_title, split_name

_client = LazyClient(timeout=20, headers=UA, follow_redirects=True)

STOP = set("""a an the of and or to in on at for with by from as is are was were be been being this that these
those which who whom whose it its their there here such than then thus also very more most much many can could may
might will would should shall has have had do does did not no nor so if into onto over under between among within
without about above below due because while whereas however therefore hence further furthermore moreover although
though both each other another same different various several significant significantly high higher highest low
lower lowest good better best large larger small smaller excellent remarkable great well shows show shown showed
exhibit exhibits exhibited demonstrate demonstrated demonstrates reported report reports used use using based via
our we they them it's one two""".split())

def web_url(u) -> str:
    """u if it is an http(s) link, else "": a record could carry a javascript: link that runs in the app's page."""
    u = (u or "").strip()
    return u if u.lower().startswith(("http://", "https://")) else ""


KW_SCHEMA = {"type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}


def keywords(text: str) -> str:
    """Short search query (<= 8 terms). The user sees it before anything is sent."""
    q = ""
    if SETTINGS["use_llm"]:
        try:
            r = ai.chat_json(
                "Extract a literature-search query from the passage: 3 to 7 technical keywords or short noun "
                "phrases (materials, gases, methods, properties). No verbs, no full sentences, no numbers unless "
                "essential. Output space-separated keywords.",
                text, KW_SCHEMA, max_tokens=40)
            q = r.get("query", "")
        except Exception:
            q = ""
    words = q.split() if q else []
    if not words:
        toks = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-]*", text)
        seen, words = set(), []
        for t in toks:
            tl = t.lower()
            if tl in STOP or len(t) < 3 or tl in seen:
                continue
            seen.add(tl)
            words.append(t)
        words.sort(key=lambda w: (not any(c.isdigit() for c in w) and not any(c.isupper() for c in w[1:]),))
    return " ".join(words[:8])


def _inv_abstract(inv):
    if not inv:
        return ""
    pos = []
    for w, idxs in inv.items():
        for i in idxs:
            pos.append((i, w))
    return " ".join(w for _, w in sorted(pos))


def openalex(q, n=20):
    params = {"search": q, "per-page": n,
              "select": "id,doi,title,publication_year,authorships,primary_location,abstract_inverted_index,"
                        "open_access,biblio,type,cited_by_count,is_retracted"}
    if SETTINGS.get("openalex_api_key"):
        params["api_key"] = SETTINGS["openalex_api_key"]
    r = _client.get("https://api.openalex.org/works", params=params)
    r.raise_for_status()
    out = []
    for w in r.json().get("results", []):
        src = ((w.get("primary_location") or {}).get("source") or {})
        bib = w.get("biblio") or {}
        pages = "–".join(p for p in [bib.get("first_page"), bib.get("last_page")] if p)
        out.append({
            "title": clean_title(w.get("title") or ""),
            "authors": [split_name(a["author"]["display_name"]) for a in w.get("authorships", [])[:30]],
            "year": w.get("publication_year"),
            "journal": src.get("display_name") or "",
            "journal_abbrev": "",
            "volume": bib.get("volume") or "", "issue": bib.get("issue") or "", "pages": pages,
            "doi": (w.get("doi") or "").replace("https://doi.org/", ""),
            "abstract": _inv_abstract(w.get("abstract_inverted_index")),
            "oa_url": web_url((w.get("open_access") or {}).get("oa_url")),
            "is_oa": (w.get("open_access") or {}).get("is_oa", False),
            "cited_by": w.get("cited_by_count", 0),
            "retracted": 1 if w.get("is_retracted") else 0,
            "doc_type": "journal-article" if w.get("type") in ("article", "review") else (w.get("type") or ""),
            "source": "OpenAlex",
        })
    return out


def semanticscholar(q, n=20):
    headers = {"x-api-key": SETTINGS["s2_api_key"]} if SETTINGS.get("s2_api_key") else {}
    r = _client.get("https://api.semanticscholar.org/graph/v1/paper/search", headers=headers,
                    params={"query": q, "limit": n,
                            "fields": "title,abstract,year,authors,venue,externalIds,openAccessPdf,journal,citationCount"})
    if r.status_code == 429:
        return []
    r.raise_for_status()
    out = []
    for p in r.json().get("data", []) or []:
        j = p.get("journal") or {}
        out.append({
            "title": p.get("title") or "",
            "authors": [split_name(a["name"]) for a in (p.get("authors") or [])[:30]],
            "year": p.get("year"),
            "journal": j.get("name") or p.get("venue") or "",
            "journal_abbrev": "",
            "volume": (j.get("volume") or "").strip(), "issue": "", "pages": (j.get("pages") or "").strip(),
            "doi": (p.get("externalIds") or {}).get("DOI", "") or "",
            "abstract": p.get("abstract") or "",
            "oa_url": web_url((p.get("openAccessPdf") or {}).get("url")),
            "is_oa": bool(web_url((p.get("openAccessPdf") or {}).get("url"))),
            "cited_by": p.get("citationCount", 0),
            "retracted": 0, "doc_type": "journal-article",
            "source": "Semantic Scholar",
        })
    return out


def arxiv(q, n=15):
    terms = " AND ".join(f"all:{w}" for w in q.split()[:6])
    r = _client.get("https://export.arxiv.org/api/query", timeout=35,
                    params={"search_query": terms, "max_results": n, "sortBy": "relevance"})
    r.raise_for_status()
    ns = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    out = []
    for e in ET.fromstring(r.text).findall("a:entry", ns):
        aid = (e.findtext("a:id", "", ns).rsplit("/abs/", 1)[-1]).split("v")[0]
        out.append({
            "title": re.sub(r"\s+", " ", e.findtext("a:title", "", ns)).strip(),
            "authors": [split_name(a.findtext("a:name", "", ns)) for a in e.findall("a:author", ns)],
            "year": int(e.findtext("a:published", "0", ns)[:4] or 0) or None,
            "journal": "arXiv", "journal_abbrev": "arXiv", "volume": "", "issue": "", "pages": f"arXiv:{aid}",
            "doi": e.findtext("arxiv:doi", "", ns) or f"10.48550/arXiv.{aid}",
            "abstract": re.sub(r"\s+", " ", e.findtext("a:summary", "", ns)).strip(),
            "oa_url": f"https://arxiv.org/pdf/{aid}", "is_oa": True, "cited_by": 0, "retracted": 0,
            "doc_type": "posted-content", "source": "arXiv",
        })
    return out


SOURCES = {"openalex": openalex, "semanticscholar": semanticscholar, "arxiv": arxiv}


def _norm_title(t):
    return re.sub(r"[^a-z0-9]", "", (t or "").lower())[:80]


def search(text: str, query: str, max_results=8):
    jobs = {k: f for k, f in SOURCES.items() if SETTINGS["online_sources"].get(k)}
    results, errors = [], {}
    with ThreadPoolExecutor(len(jobs) or 1) as ex:
        futs = {k: ex.submit(f, query) for k, f in jobs.items()}
        for k, fu in futs.items():
            try:
                results.extend(fu.result())
            except Exception as e:
                errors[k] = str(e)[:200]
    # merge duplicates (prefer record with abstract)
    merged = {}
    for r in results:
        key = (r["doi"] or "").lower() or _norm_title(r["title"])
        if not key:
            continue
        cur = merged.get(key)
        if cur is None or (not cur["abstract"] and r["abstract"]):
            if cur:
                r["oa_url"] = r["oa_url"] or cur["oa_url"]
            merged[key] = r
        elif cur and not cur["oa_url"] and r["oa_url"]:
            cur["oa_url"] = r["oa_url"]
    items = [r for r in merged.values() if r["abstract"]]
    if not items:
        return {"query": query, "results": [], "errors": errors}

    # local comparison of YOUR sentence vs each abstract sentence
    qv = ai.embed([text], "query")[0]
    sents, owner = [], []
    for i, r in enumerate(items):
        for s in textutil.split_sentences(r["abstract"]):
            if len(s) > 25:
                sents.append(s)
                owner.append(i)
    sv = ai.embed(sents, "document")
    best = {}
    for s, i, v in zip(sents, owner, sv):
        c = float(v @ qv)
        if i not in best or c > best[i][0]:
            best[i] = (c, s)
    out = []
    for i, (c, s) in best.items():
        r = items[i]
        lib = db.find_by_doi(r["doi"]) if r["doi"] else None
        if lib and lib.get("has_pdf"):
            status = "in_library"
        elif r["is_oa"] and r["oa_url"]:
            status = "open_access"
        else:
            status = "paywalled"
        out.append({"kind": "online", "doc": r, "evidence": s, "similarity": engine.sim_pct(c),
                    "verbatim": textutil.verbatim_ratio(text, s), "status": status,
                    "library_doc_id": lib["id"] if lib else None})
    out.sort(key=lambda x: -x["similarity"])
    return {"query": query, "results": out[:max_results], "errors": errors}


def judge_abstract(claim, item):
    d = item["doc"]
    return engine.judge(claim, d["abstract"], title=f"{d['title']} ({d.get('year')})", is_abstract=True,
                        similarity=item.get("similarity", 0), fallback_evidence=item.get("evidence", ""))
