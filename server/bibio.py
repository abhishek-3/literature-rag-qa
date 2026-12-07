"""BibTeX and RIS: parse (Mendeley / Zotero / JabRef / publisher exports) and write."""
import re
import unicodedata

# ------------------------------------------------------------------ LaTeX -> Unicode
_ACC = {"'": "\u0301", "`": "\u0300", "^": "\u0302", '"': "\u0308", "~": "\u0303", "=": "\u0304", ".": "\u0307",
        "u": "\u0306", "v": "\u030c", "H": "\u030b", "c": "\u0327", "k": "\u0328", "r": "\u030a"}
_SYM = {r"\ss": "ß", r"\o": "ø", r"\O": "Ø", r"\ae": "æ", r"\AE": "Æ", r"\aa": "å", r"\AA": "Å", r"\l": "ł",
        r"\L": "Ł", r"\i": "ı", r"\&": "&", r"\%": "%", r"\$": "$", r"\#": "#", r"\_": "_",
        r"\textendash": "–", r"\textemdash": "—", r"\textendash{}": "–", "---": "—", "--": "–",
        r"\textquoteright": "’", r"\textquoteleft": "‘", r"\textdegree": "°", r"\textmu": "µ", r"\textalpha": "α",
        r"\alpha": "α", r"\beta": "β", r"\gamma": "γ", r"\delta": "δ", r"\mu": "µ", r"\pi": "π", r"\sigma": "σ",
        r"\Omega": "Ω", r"\circ": "°", r"\times": "×", r"\pm": "±", r"\approx": "≈", r"\sim": "∼"}


def latex_to_text(s: str) -> str:
    if not s:
        return ""
    s = re.sub(r"\$_\{?([^}$]+)\}?\$", r"<sub>\1</sub>", s)          # $_3$  -> subscript
    s = re.sub(r"\$\^\{?([^}$]+)\}?\$", r"<sup>\1</sup>", s)
    s = re.sub(r"\\text(?:sub|subscript)\{([^}]*)\}", r"<sub>\1</sub>", s)
    s = re.sub(r"\\text(?:super|superscript)\{([^}]*)\}", r"<sup>\1</sup>", s)
    s = re.sub(r"\\textit\{([^}]*)\}|\\emph\{([^}]*)\}", lambda m: m.group(1) or m.group(2), s)
    s = re.sub(r"\{?\\([`'^\"~=.uvHckr])\s*\{?\\?([A-Za-z])\}?\}?",
               lambda m: unicodedata.normalize("NFC", m.group(2) + _ACC[m.group(1)]), s)
    for k in sorted(_SYM, key=len, reverse=True):
        s = s.replace(k + "{}", _SYM[k]).replace(k, _SYM[k])
    s = s.replace("~", " ").replace("$", "")
    s = re.sub(r"\\[a-zA-Z]+\s*", "", s)  # drop remaining commands
    s = s.replace("{", "").replace("}", "")
    return re.sub(r"\s+", " ", s).strip()


def text_to_latex(s: str) -> str:
    s = "".join({"&": r"\&", "%": r"\%", "#": r"\#", "_": r"\_"}.get(ch, ch) for ch in (s or ""))  # escape first
    s = re.sub(r"<sub>(.*?)</sub>", r"$_{\1}$", s)
    s = re.sub(r"<sup>(.*?)</sup>", r"$^{\1}$", s)
    return re.sub(r"</?i>", "", s)


def parse_name(n: str):
    n = n.strip()
    if n.startswith("{") and n.endswith("}") and n.count("{") == 1:
        return {"family": latex_to_text(n[1:-1]), "given": ""}  # {IEEE Sensors Council}: organisation
    n = n.strip("{}").strip()
    if not n:
        return None
    if "," in n:
        fam, giv = n.split(",", 1)
        return {"family": latex_to_text(fam), "given": latex_to_text(giv)}
    parts = n.split()
    if len(parts) == 1:
        return {"family": latex_to_text(parts[0]), "given": ""}
    # keep particles (van, de, von) with the family name
    i = len(parts) - 1
    while i > 1 and parts[i - 1][0].islower():
        i -= 1
    return {"family": latex_to_text(" ".join(parts[i:])), "given": latex_to_text(" ".join(parts[:i]))}


def _split_authors(s: str):
    depth, cur, out = 0, "", []
    toks = re.split(r"(\{|\}|\s+and\s+)", s)
    for t in toks:
        if t == "{":
            depth += 1
        elif t == "}":
            depth -= 1
        if re.fullmatch(r"\s+and\s+", t or "") and depth == 0:
            out.append(cur)
            cur = ""
        else:
            cur += t or ""
    out.append(cur)
    return [a for a in (parse_name(x) for x in out) if a]


# ------------------------------------------------------------------ file paths inside exports
def parse_file_field(v: str):
    """Mendeley: ':C$\\backslash$:/x/y.pdf:pdf'  Zotero: 'Full Text:C\\:\\\\x\\\\y.pdf:application/pdf'"""
    paths = []
    v = v.replace("$\\backslash$", "\\").replace("{", "").replace("}", "")
    for part in re.split(r";(?=[^;]*\.pdf)", v):
        part = part.replace("\\:", "\x00").replace("\\\\", "\\")
        segs = part.split(":")
        cand = [s.replace("\x00", ":") for s in segs if s.lower().replace("\x00", ":").endswith(".pdf")]
        if not cand:
            m = re.search(r"([A-Za-z]\x00?[\\/].*?\.pdf)", part, re.I)
            if m:
                cand = [m.group(1).replace("\x00", ":")]
        for c in cand:
            c = c.strip()
            if re.match(r"^[A-Za-z][\\/]", c):  # Mendeley sometimes drops the colon: C/Users/...
                c = c[0] + ":" + c[1:]
            paths.append(c.replace("/", "\\"))
    return paths


# ------------------------------------------------------------------ BibTeX
TYPE_MAP = {"article": "journal-article", "book": "book", "inbook": "book-chapter", "incollection": "book-chapter",
            "inproceedings": "proceedings-article", "conference": "proceedings-article", "phdthesis": "thesis",
            "mastersthesis": "thesis", "misc": "other", "techreport": "report", "unpublished": "posted-content",
            "online": "posted-content", "patent": "patent"}


def _read_value(s, i):
    """Read a BibTeX field value starting at s[i]. Returns (value, new_index)."""
    parts = []
    while i < len(s):
        while i < len(s) and s[i].isspace():
            i += 1
        if i >= len(s):
            break
        c = s[i]
        if c == "{":
            depth, j = 1, i + 1
            while j < len(s) and depth:
                depth += {"{": 1, "}": -1}.get(s[j], 0)
                j += 1
            parts.append(s[i + 1:j - 1])
            i = j
        elif c == '"':
            j, depth = i + 1, 0
            while j < len(s) and not (s[j] == '"' and depth == 0 and s[j - 1] != "\\"):
                depth += {"{": 1, "}": -1}.get(s[j], 0)
                j += 1
            parts.append(s[i + 1:j])
            i = j + 1
        else:
            m = re.match(r"[^,#}\s]+", s[i:])
            parts.append(m.group(0) if m else "")
            i += len(m.group(0)) if m else 1
        while i < len(s) and s[i].isspace():
            i += 1
        if i < len(s) and s[i] == "#":
            i += 1
            continue
        break
    return "".join(parts), i


def parse_bibtex(text: str):
    recs = []
    for m in re.finditer(r"@(\w+)\s*\{", text):
        etype = m.group(1).lower()
        if etype in ("comment", "string", "preamble"):
            continue
        i = m.end()
        km = re.match(r"\s*([^,\s]*)\s*,", text[i:])
        key = km.group(1) if km else ""
        i += km.end() if km else 0
        fields = {}
        while i < len(text):
            fm = re.match(r"\s*([A-Za-z][\w\-:]*)\s*=\s*", text[i:])
            if not fm:
                break
            name = fm.group(1).lower()
            i += fm.end()
            val, i = _read_value(text, i)
            fields[name] = val
            while i < len(text) and text[i] in " \t\r\n,":
                i += 1
            if i < len(text) and text[i] == "}":
                break
        recs.append(_bib_to_doc(etype, key, fields))
    return recs


def _bib_to_doc(etype, key, f):
    year = re.search(r"\d{4}", f.get("year", "") or f.get("date", ""))
    tags = []
    for k in ("keywords", "mendeley-tags", "tags"):
        if f.get(k):
            tags += [latex_to_text(t) for t in re.split(r"[;,]", f[k]) if t.strip()]
    title = latex_to_text(f.get("title", ""))
    return {
        "citekey": key,
        "title": title,
        "authors": _split_authors(f.get("author", "")) or _split_authors(f.get("editor", "")),
        "year": int(year.group(0)) if year else None,
        "journal": latex_to_text(f.get("journal") or f.get("journaltitle") or f.get("booktitle") or ""),
        "journal_abbrev": latex_to_text(f.get("shortjournal") or f.get("journal-abbrev") or ""),
        "volume": latex_to_text(f.get("volume", "")), "issue": latex_to_text(f.get("number") or f.get("issue") or ""),
        "pages": latex_to_text(f.get("pages", "")).replace("--", "–"),
        "publisher": latex_to_text(f.get("publisher", "")),
        "doi": re.sub(r"^https?://(dx\.)?doi\.org/", "", (f.get("doi") or "").strip()),
        "url": (f.get("url") or "").strip(),
        "abstract": latex_to_text(f.get("abstract", "")),
        "doc_type": TYPE_MAP.get(etype, "journal-article"),
        "tags": sorted(set(t for t in tags if t)),
        "files": parse_file_field(f["file"]) if f.get("file") else [],
        "note": latex_to_text(f.get("annote") or f.get("note") or ""),
    }


# ------------------------------------------------------------------ RIS
RIS_TYPES = {"JOUR": "journal-article", "BOOK": "book", "CHAP": "book-chapter", "CONF": "proceedings-article",
             "CPAPER": "proceedings-article", "THES": "thesis", "RPRT": "report", "GEN": "other", "ELEC": "other",
             "UNPB": "posted-content", "PAT": "patent", "EJOUR": "journal-article"}


def parse_ris(text: str):
    recs, cur = [], None
    for line in text.splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])\s{1,2}-\s?(.*)$", line.rstrip())
        if not m:
            if cur is not None and cur.get("_last") and line.strip():
                cur[cur["_last"]][-1] += " " + line.strip()
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "TY":
            cur = {"_last": None}
        if cur is None:
            continue
        if tag == "ER":
            recs.append(_ris_to_doc(cur))
            cur = None
            continue
        cur.setdefault(tag, []).append(val)
        cur["_last"] = tag
    if cur:
        recs.append(_ris_to_doc(cur))
    return recs


def _ris_to_doc(r):
    g = lambda *ks: next((r[k][0] for k in ks if r.get(k)), "")
    year = re.search(r"\d{4}", g("PY", "Y1", "DA"))
    sp, ep = g("SP"), g("EP")
    files = []
    for k in ("L1", "L2", "L4"):
        for v in r.get(k, []):
            v = re.sub(r"^file:///?", "", v).replace("%20", " ")
            if v.lower().endswith(".pdf"):
                files.append(v.replace("/", "\\"))
    authors = [a for a in (parse_name(x) for x in r.get("AU", []) + r.get("A1", [])) if a]
    return {
        "citekey": g("ID"),
        "title": g("TI", "T1"),
        "authors": authors,
        "year": int(year.group(0)) if year else None,
        "journal": g("T2", "JO", "JF", "BT"),
        "journal_abbrev": g("J2", "JA"),
        "volume": g("VL"), "issue": g("IS"),
        "pages": f"{sp}–{ep}" if sp and ep else sp,
        "publisher": g("PB"),
        "doi": re.sub(r"^https?://(dx\.)?doi\.org/", "", g("DO")),
        "url": g("UR"),
        "abstract": g("AB", "N2"),
        "doc_type": RIS_TYPES.get(g("TY"), "journal-article"),
        "tags": sorted(set(r.get("KW", []))),
        "files": files,
        "note": g("N1"),
    }


def parse_any(text: str, filename=""):
    if filename.lower().endswith(".ris") or re.search(r"^TY\s{1,2}-", text, re.M):
        return parse_ris(text)
    return parse_bibtex(text)


# ------------------------------------------------------------------ writers
INV_TYPE = {"journal-article": "article", "book": "book", "book-chapter": "incollection",
            "proceedings-article": "inproceedings", "thesis": "phdthesis", "report": "techreport",
            "posted-content": "misc", "patent": "patent"}
INV_RIS = {"journal-article": "JOUR", "book": "BOOK", "book-chapter": "CHAP", "proceedings-article": "CONF",
           "thesis": "THES", "report": "RPRT", "posted-content": "UNPB", "patent": "PAT"}


def make_keys(docs):
    seen, keys = {}, {}
    for d in docs:
        fam = re.sub(r"[^A-Za-z]", "", unicodedata.normalize("NFKD", ((d.get("authors") or [{}])[0].get("family") or "Anon")))
        word = next((w for w in re.findall(r"[A-Za-z]{4,}", re.sub(r"<[^>]+>", "", d.get("title") or ""))
                     if w.lower() not in {"with", "from", "that", "this", "their", "based", "using", "into"}), "")
        base = f"{fam}{d.get('year') or ''}{word.capitalize()}" or "ref"
        n = seen.get(base, 0)
        seen[base] = n + 1
        keys[d["id"]] = base + ("" if n == 0 else chr(ord("a") + n))
    return keys


def to_bibtex(docs, tags_by_doc=None):
    keys, out = make_keys(docs), []
    for d in docs:
        f = []
        add = lambda k, v: f.append(f"  {k} = {{{v}}}") if v not in (None, "", []) else None
        add("title", text_to_latex(d.get("title")))
        add("author", " and ".join(f"{text_to_latex(a.get('family', ''))}, {text_to_latex(a.get('given', ''))}".strip(", ")
                                   for a in d.get("authors") or []))
        add("journal" if d.get("doc_type", "journal-article") == "journal-article" else "booktitle", text_to_latex(d.get("journal")))
        add("year", d.get("year"))
        add("volume", d.get("volume"))
        add("number", d.get("issue"))
        add("pages", (d.get("pages") or "").replace("–", "--"))
        add("publisher", text_to_latex(d.get("publisher")))
        add("doi", d.get("doi"))
        add("url", d.get("url"))
        add("abstract", text_to_latex(d.get("abstract")))
        add("keywords", ", ".join((tags_by_doc or {}).get(d["id"], [])))
        if d.get("has_pdf") and d.get("path"):
            add("file", ":" + d["path"].replace("\\", "/").replace(":", "\\:", 1) + ":PDF")
        out.append(f"@{INV_TYPE.get(d.get('doc_type'), 'article')}{{{keys[d['id']]},\n" + ",\n".join(f) + "\n}")
    return "\n\n".join(out) + "\n"


def to_ris(docs, tags_by_doc=None):
    out = []
    for d in docs:
        L = [f"TY  - {INV_RIS.get(d.get('doc_type'), 'JOUR')}"]
        add = lambda k, v: L.append(f"{k}  - {v}") if v not in (None, "") else None
        add("TI", re.sub(r"<[^>]+>", "", d.get("title") or ""))
        for a in d.get("authors") or []:
            add("AU", f"{a.get('family', '')}, {a.get('given', '')}".strip(", "))
        add("T2", d.get("journal"))
        add("J2", d.get("journal_abbrev"))
        add("PY", d.get("year"))
        add("VL", d.get("volume"))
        add("IS", d.get("issue"))
        pg = (d.get("pages") or "").replace("--", "–")
        if "–" in pg or "-" in pg:
            sp, ep = re.split(r"[–-]", pg, 1)
            add("SP", sp)
            add("EP", ep)
        else:
            add("SP", pg)
        add("PB", d.get("publisher"))
        add("DO", d.get("doi"))
        add("UR", d.get("url"))
        add("AB", d.get("abstract"))
        for t in (tags_by_doc or {}).get(d["id"], []):
            add("KW", t)
        if d.get("has_pdf") and d.get("path"):
            add("L1", d["path"])
        L.append("ER  - ")
        out.append("\n".join(L))
    return "\n\n".join(out) + "\n"
