"""Citation style formatters (deterministic rules, so formatting is always exact).
Each style returns in-text markers and HTML bibliography entries."""
import html
import re

STYLES = {
    "elsevier-numeric": {"name": "Elsevier numeric (Sensors & Actuators B, Appl. Surf. Sci.)", "numeric": True, "mark": "bracket"},
    "acs": {"name": "ACS (ACS Sensors, ACS Nano, J. Phys. Chem. C)", "numeric": True, "mark": "super"},
    "rsc": {"name": "RSC (J. Mater. Chem. A, Nanoscale)", "numeric": True, "mark": "super"},
    "nature": {"name": "Nature / npj", "numeric": True, "mark": "super"},
    "ieee": {"name": "IEEE (IEEE Sensors J., Trans. Electron Devices)", "numeric": True, "mark": "bracket"},
    "vancouver": {"name": "Vancouver", "numeric": True, "mark": "bracket"},
    "apa": {"name": "APA 7th", "numeric": False},
    "harvard": {"name": "Harvard", "numeric": False},
    "chicago": {"name": "Chicago author-date", "numeric": False},
    "mla": {"name": "MLA 9th", "numeric": False},
}

e = html.escape


def _initials(given, dots=True, space=True):
    parts = re.split(r"[\s\-]+", (given or "").strip())
    ini = [p[0].upper() + ("." if dots else "") for p in parts if p]
    return e((" " if space else "").join(ini))  # bibliography entries are HTML


def _fam(a):
    return a.get("family") or ""


def _pages(p, dash="–"):
    return (p or "").replace("--", "-").replace("-", dash) if p else ""


def _doi_url(d):
    return f"https://doi.org/{d['doi']}" if d.get("doi") else (d.get("url") or "")


# ISO-4 abbreviations for journals common in MXene / gas-sensor / DFT / ML work (used when Crossref has none)
ABBREV = {
    "advanced materials": "Adv. Mater.", "advanced functional materials": "Adv. Funct. Mater.",
    "advanced energy materials": "Adv. Energy Mater.", "advanced science": "Adv. Sci.",
    "acs nano": "ACS Nano", "acs sensors": "ACS Sens.", "acs applied materials & interfaces": "ACS Appl. Mater. Interfaces",
    "acs applied nano materials": "ACS Appl. Nano Mater.", "acs applied electronic materials": "ACS Appl. Electron. Mater.",
    "nano letters": "Nano Lett.", "chemistry of materials": "Chem. Mater.",
    "journal of the american chemical society": "J. Am. Chem. Soc.",
    "the journal of physical chemistry c": "J. Phys. Chem. C", "the journal of physical chemistry letters": "J. Phys. Chem. Lett.",
    "journal of physical chemistry c": "J. Phys. Chem. C",
    "sensors and actuators b: chemical": "Sens. Actuators B Chem.", "sensors and actuators a: physical": "Sens. Actuators A Phys.",
    "ieee sensors journal": "IEEE Sens. J.", "ieee transactions on electron devices": "IEEE Trans. Electron Devices",
    "applied surface science": "Appl. Surf. Sci.", "nature communications": "Nat. Commun.", "nature materials": "Nat. Mater.",
    "nature reviews materials": "Nat. Rev. Mater.", "nature nanotechnology": "Nat. Nanotechnol.",
    "npj computational materials": "npj Comput. Mater.", "npj 2d materials and applications": "npj 2D Mater. Appl.",
    "physical review letters": "Phys. Rev. Lett.", "physical review b": "Phys. Rev. B", "physical review materials": "Phys. Rev. Mater.",
    "journal of materials chemistry a": "J. Mater. Chem. A", "journal of materials chemistry c": "J. Mater. Chem. C",
    "nanoscale": "Nanoscale", "small": "Small", "carbon": "Carbon", "2d materials": "2D Mater.",
    "chemical engineering journal": "Chem. Eng. J.", "journal of alloys and compounds": "J. Alloys Compd.",
    "computational materials science": "Comput. Mater. Sci.", "journal of chemical physics": "J. Chem. Phys.",
    "the journal of chemical physics": "J. Chem. Phys.", "physical chemistry chemical physics": "Phys. Chem. Chem. Phys.",
    "sensors": "Sensors", "chemical reviews": "Chem. Rev.", "chemical society reviews": "Chem. Soc. Rev.",
    "materials today": "Mater. Today", "nano energy": "Nano Energy", "rsc advances": "RSC Adv.",
    "journal of computational chemistry": "J. Comput. Chem.", "computer physics communications": "Comput. Phys. Commun.",
}


def _j(d, abbrev=False):
    if abbrev:
        known = ABBREV.get((d.get("journal") or "").lower().strip())
        return known or d.get("journal_abbrev") or d.get("journal") or ""
    return d.get("journal") or ""


_SAFE = re.compile(r"&lt;(/?)(sub|sup|i)&gt;")


def _title(d):
    """Escaped title that keeps <sub>/<sup>/<i> so formulas like Ti3C2Tx render properly."""
    return _SAFE.sub(r"<\1\2>", html.escape((d.get("title") or "").rstrip(".")))


def _and(names, conj="and", oxford=True):
    if not names:
        return ""
    if len(names) == 1:
        return names[0]
    if len(names) == 2:
        return f"{names[0]} {conj} {names[1]}"
    return ", ".join(names[:-1]) + ("," if oxford else "") + f" {conj} " + names[-1]


# ------------------------------------------------------------------ bibliography entries
def bib_entry(style, d):
    A = d.get("authors") or []
    y = e(str(d.get("year") or "n.d."))
    vol, iss, pg = d.get("volume") or "", d.get("issue") or "", _pages(d.get("pages"))
    doi = _doi_url(d)
    t = _title(d)

    if style == "apa":
        names = [f"{e(_fam(a))}, {_initials(a.get('given'))}".strip(", ") for a in A]
        if len(names) > 20:
            names = names[:19] + ["... " + names[-1]]
        au = _and(names, "&", oxford=True) if len(names) > 1 else (names[0] if names else "")
        s = f"{au} ({y}). {t}. <i>{e(_j(d))}</i>"
        if vol:
            s += f", <i>{e(vol)}</i>" + (f"({e(iss)})" if iss else "")
        if pg:
            s += f", {e(pg)}"
        s += "."
        if doi:
            s += f" {e(doi)}"
        return s

    if style == "harvard":
        names = [f"{e(_fam(a))}, {_initials(a.get('given'), space=False)}" for a in A]
        au = _and(names, "and", oxford=False)
        s = f"{au} ({y}) '{t}', <i>{e(_j(d))}</i>"
        if vol:
            s += f", {e(vol)}" + (f"({e(iss)})" if iss else "")
        if pg:
            s += f", pp. {e(pg)}"
        s += "."
        if d.get("doi"):
            s += f" doi:{e(d['doi'])}."
        return s

    if style == "chicago":
        names = []
        for i, a in enumerate(A[:10]):
            names.append(f"{e(_fam(a))}, {e(a.get('given',''))}" if i == 0 else f"{e(a.get('given',''))} {e(_fam(a))}")
        if len(A) > 10:
            names = names[:7] + ["et al"]
        au = _and(names, "and")
        s = f"{au}. {y}. “{t}.” <i>{e(_j(d))}</i>"
        if vol:
            s += f" {e(vol)}" + (f" ({e(iss)})" if iss else "")
        if pg:
            s += f": {e(pg)}"
        s += "."
        if doi:
            s += f" {e(doi)}."
        return s

    if style == "mla":
        if not A:
            au = ""
        elif len(A) == 1:
            au = f"{e(_fam(A[0]))}, {e(A[0].get('given',''))}"
        elif len(A) == 2:
            au = f"{e(_fam(A[0]))}, {e(A[0].get('given',''))}, and {e(A[1].get('given',''))} {e(_fam(A[1]))}"
        else:
            au = f"{e(_fam(A[0]))}, {e(A[0].get('given',''))}, et al"
        s = f"{au}. “{t}.” <i>{e(_j(d))}</i>"
        if vol:
            s += f", vol. {e(vol)}"
        if iss:
            s += f", no. {e(iss)}"
        s += f", {y}"
        if pg:
            s += f", pp. {e(pg)}"
        if doi:
            s += f", {e(doi)}"
        return s + "."

    if style == "ieee":
        names = [f"{_initials(a.get('given'))} {e(_fam(a))}".strip() for a in A]
        if len(names) > 6:
            names = [names[0] + " <i>et al.</i>"]
        au = _and(names, "and", oxford=True)
        s = f"{au}, “{t},” <i>{e(_j(d, True))}</i>"
        if vol:
            s += f", vol. {e(vol)}"
        if iss:
            s += f", no. {e(iss)}"
        if pg:
            s += f", {'pp.' if '–' in pg else 'Art. no.' if not pg[0].isdigit() or len(pg) > 5 else 'p.'} {e(pg)}"
        s += f", {y}"
        if d.get("doi"):
            s += f", doi: {e(d['doi'])}"
        return s + "."

    if style == "elsevier-numeric":
        names = [f"{_initials(a.get('given'), space=False)} {e(_fam(a))}".strip() for a in A]
        if len(names) > 10:
            names = names[:10] + ["et al."]
        s = f"{', '.join(names)}, {t}, {e(_j(d, True))}"
        if vol:
            s += f" {e(vol)}"
        s += f" ({y})"
        if pg:
            s += f" {e(pg)}"
        s += "."
        if doi:
            s += f" {e(doi)}."
        return s

    if style == "acs":
        names = [f"{e(_fam(a))}, {_initials(a.get('given'))}" for a in A]
        s = f"{'; '.join(names)} {t}. <i>{e(_j(d, True))}</i> <b>{y}</b>"
        if vol:
            s += f", <i>{e(vol)}</i>"
        if iss:
            s += f" ({e(iss)})"
        if pg:
            s += f", {e(pg)}"
        s += "."
        if doi:
            s += f" {e(doi)}."
        return s

    if style == "rsc":
        names = [f"{_initials(a.get('given'))} {e(_fam(a))}".strip() for a in A]
        au = _and(names, "and", oxford=False)
        s = f"{au}, <i>{e(_j(d, True))}</i>, {y}"
        if vol:
            s += f", <b>{e(vol)}</b>"
        if pg:
            s += f", {e(pg)}"
        return s + "."

    if style == "nature":
        names = [f"{e(_fam(a))}, {_initials(a.get('given'))}" for a in A]
        if len(names) > 5:
            au = names[0] + " <i>et al.</i>"
        else:
            au = (", ".join(names[:-1]) + " &amp; " + names[-1]) if len(names) > 1 else "".join(names)
        s = f"{au} {t}. <i>{e(_j(d, True))}</i>"
        if vol:
            s += f" <b>{e(vol)}</b>,"
        if pg:
            s += f" {e(pg)}"
        s += f" ({y})."
        return s

    if style == "vancouver":
        names = [f"{e(_fam(a))} {_initials(a.get('given'), dots=False, space=False)}" for a in A]
        if len(names) > 6:
            names = names[:6] + ["et al"]
        j = re.sub(r"\.", "", _j(d, True))
        s = f"{', '.join(names)}. {t}. {e(j)}. {y}"
        if vol:
            s += f";{e(vol)}"
        if iss:
            s += f"({e(iss)})"
        if pg:
            s += f":{e(pg.replace('–', '-'))}"
        s += "."
        if d.get("doi"):
            s += f" doi:{e(d['doi'])}"
        return s

    raise ValueError(f"Unknown style {style}")


# ------------------------------------------------------------------ in-text markers
def _author_date(style, docs):
    parts = []
    for d in docs:
        A = d.get("authors") or []
        y = d.get("year") or "n.d."
        if not A:
            name = (d.get("title") or "Anon.")[:30]
        elif len(A) == 1:
            name = _fam(A[0])
        elif len(A) == 2:
            conj = " & " if style == "apa" else " and "
            name = _fam(A[0]) + conj + _fam(A[1])
        else:
            name = _fam(A[0]) + " et al."
        if style == "mla":
            parts.append(name.replace(" & ", " and "))
        elif style in ("chicago",):
            parts.append(f"{name} {y}")
        else:
            parts.append(f"{name}, {y}")
    return "(" + "; ".join(parts) + ")"


def _compress(nums):
    nums = sorted(set(nums))
    out, i = [], 0
    while i < len(nums):
        j = i
        while j + 1 < len(nums) and nums[j + 1] == nums[j] + 1:
            j += 1
        if j - i >= 2:
            out.append(f"{nums[i]}–{nums[j]}")
        else:
            out.extend(str(n) for n in nums[i:j + 1])
        i = j + 1
    return out


def _tidy(s: str) -> str:
    """Remove artefacts of missing fields (empty italics, doubled punctuation)."""
    for _ in range(3):
        s = re.sub(r"<(i|b)>\s*</\1>", "", s)
        s = re.sub(r"\(\s*\)", "", s)
        s = re.sub(r"\s+([,.;:])", r"\1", s)
        s = re.sub(r"([,;:])\s*([,.;:])", r"\2", s)
        s = re.sub(r"\.(\s*\.)+", ".", s)
        s = re.sub(r"\s{2,}", " ", s)
    return s.strip()


def render(style, citations, docs_by_key):
    """citations: list of lists of keys, in document order.
    Returns {intext: [{text, superscript}], bibliography: [html], order: [keys]}"""
    st = STYLES[style]
    order = []
    for c in citations:
        for k in c:
            if k in docs_by_key and k not in order:
                order.append(k)
    intext = []
    if st["numeric"]:
        num = {k: i + 1 for i, k in enumerate(order)}
        for c in citations:
            parts = _compress([num[k] for k in c if k in num])
            if st["mark"] == "super":
                intext.append({"text": ",".join(parts), "superscript": True})
            elif style == "vancouver":
                intext.append({"text": "(" + ",".join(parts) + ")", "superscript": False})
            elif style == "ieee":
                # IEEE: [1], [2] for two refs, [1]–[4] for ranges
                intext.append({"text": ", ".join("[" + p.replace("–", "]–[") + "]" for p in parts),
                               "superscript": False})
            else:
                intext.append({"text": "[" + ", ".join(parts) + "]", "superscript": False})
        bib = []
        for k in order:
            entry = _tidy(bib_entry(style, docs_by_key[k]))
            n = num[k]
            label = {"ieee": f"[{n}]", "elsevier-numeric": f"[{n}]", "acs": f"({n})", "rsc": f"{n}",
                     "nature": f"{n}.", "vancouver": f"{n}."}[style]
            bib.append(f"{label} {entry}")
    else:
        for c in citations:
            ds = [docs_by_key[k] for k in c if k in docs_by_key]
            intext.append({"text": _author_date(style, ds), "superscript": False})
        ordered = sorted(order, key=lambda k: (_fam((docs_by_key[k].get("authors") or [{}])[0]).lower(),
                                               docs_by_key[k].get("year") or 0))
        bib = [_tidy(bib_entry(style, docs_by_key[k])) for k in ordered]
        order = ordered
    return {"intext": intext, "bibliography": bib, "order": order}
