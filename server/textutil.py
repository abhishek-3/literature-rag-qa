"""PDF text extraction, cleaning, sentence splitting and chunking."""
import re
import difflib

import pymupdf

ABBREV = ["et al", "e.g", "i.e", "Fig", "Figs", "Eq", "Eqs", "Ref", "Refs", "vs", "cf", "approx",
          "ca", "Dr", "Prof", "No", "Vol", "pp", "resp", "Tab", "Sect", "Ch", "Suppl", "al", "etc",
          "Inc", "Ltd", "Corp", "Jr", "St", "Mr", "Ms", "viz", "wt", "at", "min", "max"]
_abbr_re = re.compile(r"\b(" + "|".join(re.escape(a) for a in ABBREV) + r")\.", re.I)
_split_re = re.compile(r"(?<=[.!?])[\"')\]]?\s+(?=[A-Z0-9(\[\"'])")
REF_HEAD = re.compile(r"^\s*(references|reference list|bibliography|references and notes|notes and references|literature cited)\s*:?\s*$", re.I)
WORD = re.compile(r"[A-Za-z0-9]+(?:[-'][A-Za-z0-9]+)*")


def clean(t: str) -> str:
    t = t.replace("\u00ad", "").replace("\ufb01", "fi").replace("\ufb02", "fl")
    t = re.sub(r"-\n(?=[a-z])", "", t)
    t = re.sub(r"\s*\n\s*", " ", t)
    t = re.sub(r"\s{2,}", " ", t)
    return t.strip()


def split_sentences(text: str):
    text = _abbr_re.sub(lambda m: m.group(1) + "\u2024", text)
    text = re.sub(r"(\d)\.(\d)", "\\1\u2024\\2", text)
    text = re.sub(r"\b([A-Z])\.\s(?=[A-Z])", "\\1\u2024 ", text)  # initials
    parts = _split_re.split(text)
    out = []
    for p in parts:
        p = p.replace("\u2024", ".").strip()
        if p:
            out.append(p)
    return out


def good_sentence(s: str) -> bool:
    if len(s) < 30 or len(s) > 1200:
        return False
    letters = sum(c.isalpha() for c in s)
    return letters / max(len(s), 1) > 0.55 and len(WORD.findall(s)) >= 6


def extract_pages(path: str):
    """Returns (pages: list[str], meta: dict, first_page_dict). Drops header/footer lines and reference list."""
    doc = pymupdf.open(path)
    pages = []
    ref_cut = None
    n = doc.page_count
    for i, page in enumerate(doc):
        h = page.rect.height or 1
        blocks = page.get_text("blocks", flags=pymupdf.TEXT_DEHYPHENATE)
        kept = []
        for b in blocks:
            x0, y0, x1, y1, txt, _bn, btype = b[:7]
            if btype != 0:
                continue
            raw = txt.strip()
            if not raw:
                continue
            if (y1 < 0.06 * h or y0 > 0.94 * h) and len(raw) < 120:
                continue  # running header / footer / page number
            if ref_cut is None and i >= max(1, int(n * 0.4)) and REF_HEAD.match(raw.split("\n")[0]) and len(raw) < 40:
                ref_cut = (i, len(kept))
                break
            kept.append(clean(raw))
        pages.append(" ".join(kept))
        if ref_cut is not None:
            break
    meta = doc.metadata or {}
    first = doc[0].get_text("dict") if n else {}
    first_text = doc[0].get_text() if n else ""
    second_text = doc[1].get_text() if n > 1 else ""
    doc.close()
    return pages, meta, first, first_text + "\n" + second_text, n


def make_chunks(pages, window=3, stride=2, max_chars=1100):
    """Sliding windows of sentences. Returns list of (page_number_1based, text)."""
    sents = []
    for pi, ptxt in enumerate(pages):
        for s in split_sentences(ptxt):
            if good_sentence(s):
                sents.append((pi + 1, s))
    chunks = []
    i = 0
    while i < len(sents):
        group = sents[i:i + window]
        text = " ".join(s for _, s in group)
        if len(text) > max_chars:
            text = text[:max_chars]
        chunks.append((group[0][0], text))
        if i + window >= len(sents):
            break
        i += stride
    return chunks


def words(s):
    return [w.lower() for w in WORD.findall(s)]


def verbatim_ratio(a: str, b: str) -> float:
    """How much of sentence a appears word-for-word in b (0-100). Longest-matching-blocks coverage."""
    wa, wb = words(a), words(b)
    if not wa or not wb:
        return 0.0
    sm = difflib.SequenceMatcher(None, wa, wb, autojunk=False)
    covered = sum(bl.size for bl in sm.get_matching_blocks() if bl.size >= 3)
    return round(100.0 * covered / len(wa), 1)


def best_fuzzy_sentence(target: str, text: str):
    """Find the sentence in text most similar (lexically) to target. Used to validate LLM quotes."""
    best, score = None, 0.0
    for s in split_sentences(text):
        r = difflib.SequenceMatcher(None, target.lower(), s.lower()).ratio()
        if r > score:
            best, score = s, r
    return best, score
