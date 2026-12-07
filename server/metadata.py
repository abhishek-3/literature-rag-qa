"""Bibliographic metadata: DOI / arXiv detection in the PDF, then Crossref / arXiv lookup.
Only the identifier (DOI or arXiv id) is sent online, never your document or PDF text."""
import datetime
import re
import xml.etree.ElementTree as ET

import httpx

UA = {"User-Agent": "ReferenceTracker/1.0 (local desktop reference manager)"}
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>()\[\]{},;]+[^\s\"<>()\[\]{},;.])", re.I)
ARXIV_RE = re.compile(r"arXiv:\s?(\d{4}\.\d{4,5})(v\d+)?", re.I)
YEAR_RE = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")

class LazyClient:
    """httpx.Client created on first use: building one loads the CA bundle (~1 s), which slowed app start-up."""
    def __init__(self, **kw):
        self._kw, self._c = kw, None

    def __getattr__(self, name):
        if self._c is None:
            self._c = httpx.Client(**self._kw)
        return getattr(self._c, name)


_client = LazyClient(timeout=15, headers=UA, follow_redirects=True)


def find_doi(meta: dict, text: str):
    for src in (meta.get("subject", ""), meta.get("keywords", ""), text):
        m = DOI_RE.search(src or "")
        if m:
            doi = m.group(1).rstrip(".")
            doi = re.sub(r"(\.pdf|/full|/abstract)$", "", doi, flags=re.I)
            return doi
    return None


def find_arxiv(text: str):
    m = ARXIV_RE.search(text or "")
    return m.group(1) if m else None


def crossref(doi: str):
    r = _client.get(f"https://api.crossref.org/works/{doi}")
    if r.status_code != 200:
        return None
    m = r.json()["message"]
    year = None
    for k in ("published-print", "issued", "published-online", "created"):
        try:
            year = int(m[k]["date-parts"][0][0])
            break
        except Exception:
            continue
    authors = [{"family": a.get("family") or a.get("name", ""), "given": a.get("given", "")}
               for a in m.get("author", [])]
    abstract = re.sub(r"<[^>]+>", " ", m.get("abstract", "") or "").strip()
    retracted = any((u.get("type") or "").lower() in ("retraction", "removal")
                    for u in m.get("updated-by", []) or [])
    return {
        "title": clean_title((m.get("title") or [""])[0]),
        "authors": authors,
        "year": year,
        "journal": (m.get("container-title") or [""])[0],
        "journal_abbrev": (m.get("short-container-title") or [""])[0],
        "volume": m.get("volume", ""),
        "issue": m.get("issue", ""),
        "pages": m.get("page", "") or m.get("article-number", ""),
        "publisher": m.get("publisher", ""),
        "doi": m.get("DOI", doi),
        "url": m.get("URL", ""),
        "doc_type": m.get("type", "journal-article"),
        "abstract": re.sub(r"\s+", " ", abstract),
        "retracted": 1 if retracted else 0,
        "meta_source": "crossref",
    }


def arxiv(aid: str):
    r = _client.get("https://export.arxiv.org/api/query", params={"id_list": aid})
    if r.status_code != 200:
        return None
    ns = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
    root = ET.fromstring(r.text)
    e = root.find("a:entry", ns)
    if e is None:
        return None
    names = [a.findtext("a:name", "", ns) for a in e.findall("a:author", ns)]
    doi = e.findtext("arxiv:doi", "", ns)
    if doi:
        cr = crossref(doi)
        if cr:
            return cr
    return {
        "title": re.sub(r"\s+", " ", e.findtext("a:title", "", ns)).strip(),
        "authors": [split_name(n) for n in names],
        "year": int(e.findtext("a:published", "0000", ns)[:4]) or None,
        "journal": "arXiv", "journal_abbrev": "arXiv",
        "volume": "", "issue": "", "pages": f"arXiv:{aid}",
        "publisher": "arXiv", "doi": f"10.48550/arXiv.{aid}",
        "url": f"https://arxiv.org/abs/{aid}", "doc_type": "posted-content",
        "abstract": re.sub(r"\s+", " ", e.findtext("a:summary", "", ns)).strip(),
        "meta_source": "arxiv",
    }


def clean_title(t: str) -> str:
    """Keep chemical-formula markup (<sub>, <sup>, <i>), drop any other tags, collapse whitespace."""
    t = re.sub(r"</?(?!(?:sub|sup|i)\b)[A-Za-z][^>]*>", "", t or "")
    t = re.sub(r"(</su[bp]>)[ \t]*\n\s*", r"\1", t)  # Crossref XML line breaks inside formulas
    t = re.sub(r"\s*(<su[bp]>)\s*", r"\1", t)
    t = re.sub(r"\s*(</su[bp]>)", r"\1", t)
    return re.sub(r"\s+", " ", t).strip()


def split_name(n: str):
    n = n.strip()
    if "," in n:
        fam, giv = n.split(",", 1)
        return {"family": fam.strip(), "given": giv.strip()}
    parts = n.split()
    if len(parts) == 1:
        return {"family": parts[0], "given": ""}
    return {"family": parts[-1], "given": " ".join(parts[:-1])}


def title_from_layout(first_page_dict, meta):
    t = (meta.get("title") or "").strip()
    bad = ("microsoft word", "untitled", ".doc", ".pdf", "manuscript")
    if len(t) > 15 and not any(b in t.lower() for b in bad):
        return t
    spans = []
    for b in first_page_dict.get("blocks", []):
        for line in b.get("lines", []):
            for s in line.get("spans", []):
                txt = s.get("text", "").strip()
                if len(txt) > 3:
                    spans.append((round(s.get("size", 0), 1), line["bbox"][1], txt))
    if not spans:
        return ""
    top = [s for s in spans if s[1] < 500]
    if not top:
        top = spans
    big = max(s[0] for s in top)
    title = " ".join(s[2] for s in sorted(top, key=lambda s: s[1]) if s[0] == big)
    return title[:300]


def local_metadata(meta, first_page_dict, text, path):
    from pathlib import Path
    authors = []
    if meta.get("author"):
        for n in re.split(r";|,\s(?=[A-Z][a-z]+\s[A-Z])| and ", meta["author"]):
            if n.strip():
                authors.append(split_name(n))
    now = datetime.date.today().year
    years = [y for y in YEAR_RE.findall(text[:4000]) if int(y) <= now]  # a future year is a number, not a date
    title = title_from_layout(first_page_dict, meta) or Path(path).stem
    return {
        "title": title, "authors": authors,
        "year": int(max(set(years), key=lambda y: (years.count(y), y))) if years else None,
        "journal": "", "journal_abbrev": "", "volume": "", "issue": "", "pages": "",
        "publisher": "", "doi": "", "url": "", "doc_type": "journal-article",
        "abstract": "", "meta_source": "pdf",
    }


def resolve(meta, first_page_dict, text, path, online=True):
    doi = find_doi(meta, text)
    aid = find_arxiv(text)
    if online:
        try:
            if doi:
                r = crossref(doi)
                if r:
                    return r
            if aid:
                r = arxiv(aid)
                if r:
                    return r
        except Exception:
            pass
    loc = local_metadata(meta, first_page_dict, text, path)
    if doi:
        loc["doi"] = doi
    return loc
