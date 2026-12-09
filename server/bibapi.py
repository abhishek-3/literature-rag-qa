"""Import / export endpoints for BibTeX and RIS (Mendeley, Zotero, JabRef, EndNote, publishers)."""
import json
import os
import re
import secrets
from pathlib import Path

from fastapi import APIRouter, Body, HTTPException

import bibio
import db
import index
import organize

router = APIRouter()
FIELDS = ["title", "authors", "year", "journal", "journal_abbrev", "volume", "issue", "pages", "publisher", "doi",
          "url", "abstract", "doc_type"]


def _norm_title(t):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"<[^>]+>", "", (t or "").lower()))[:120]


def _find_existing(rec):
    if rec.get("doi"):
        d = db.find_by_doi(rec["doi"])
        if d:
            return d
    nt = _norm_title(rec.get("title"))
    if len(nt) > 20:
        for r in db.q("SELECT id, title FROM documents"):
            if _norm_title(r["title"]) == nt:
                return db.get_doc(r["id"])
    return None


def _apply(doc, rec, overwrite):
    """Copy record fields onto a library doc. overwrite=True when the doc's details are weak (read from PDF)."""
    upd = {}
    for k in FIELDS:
        v = rec.get(k)
        if v in (None, "", []):
            continue
        if overwrite or not doc.get(k):
            upd[k] = v
    if upd:
        if overwrite:
            upd["meta_source"] = "import"
        db.update_doc(doc["id"], **upd)


def import_records(recs, collection_name=None):
    stats = {"records": len(recs), "new_with_pdf": 0, "new_without_pdf": 0, "updated_existing": 0,
             "pdf_linked": 0, "pdf_missing": 0}
    coll_id = organize.ensure_collection(collection_name) if collection_name else None
    for rec in recs:
        if not (rec.get("title") or rec.get("doi")):
            continue
        doc = _find_existing(rec)
        # only local PDFs: a shared .bib could list an .exe (later "opened") or a network share
        pdf = next((p for p in rec.get("files", []) if str(p).lower().endswith(".pdf")
                    and not str(p).startswith(("\\\\", "//")) and os.path.isfile(p)), None)
        if rec.get("files") and not pdf:
            stats["pdf_missing"] += 1
        if pdf:
            status, did = index.add_file(Path(pdf))
            if did:
                pdf_doc = db.get_doc(did)
                if doc and doc["id"] != did and not doc.get("has_pdf"):
                    # merge: a metadata-only record now gets its PDF
                    db.x("DELETE FROM documents WHERE id=?", (doc["id"],))
                    for t in ("doc_collections", "doc_tags", "annotations"):
                        db.x(f"UPDATE OR IGNORE {t} SET doc_id=? WHERE doc_id=?", (did, doc["id"]))
                weak = pdf_doc.get("meta_source") in (None, "pdf") or status == "added"
                _apply(pdf_doc, rec, overwrite=weak)
                if status == "added":
                    db.update_doc(did, meta_source="import")
                    stats["new_with_pdf"] += 1
                else:
                    stats["updated_existing"] += 1
                stats["pdf_linked"] += 1
                doc = db.get_doc(did)
        elif doc:
            _apply(doc, rec, overwrite=doc.get("meta_source") == "pdf")
            stats["updated_existing"] += 1
        else:
            did = db.x("INSERT INTO documents(key, title, authors, has_pdf, status, meta_source, added_at) "
                       "VALUES (?,?, '[]', 0, 'metadata', 'import', ?)",
                       (secrets.token_hex(5), rec.get("title"), db.now()))
            doc = db.get_doc(did)
            _apply(doc, rec, overwrite=True)
            stats["new_without_pdf"] += 1
            doc = db.get_doc(did)
        for t in rec.get("tags", []):
            db.x("INSERT OR IGNORE INTO tags(name) VALUES (?)", (t[:80],))
            tid = db.q("SELECT id FROM tags WHERE name=?", (t[:80],), one=True)["id"]
            db.x("INSERT OR IGNORE INTO doc_tags(doc_id, tag_id) VALUES (?,?)", (doc["id"], tid))
        if rec.get("note") and not doc.get("notes"):
            db.update_doc(doc["id"], notes=rec["note"])
        if coll_id:
            organize.add_to_collection(doc["id"], coll_id)
    return stats


@router.post("/api/import")
def api_import(body: dict = Body(...)):
    """{path} of a .bib/.ris file, or {text, filename}. Optional collection name."""
    if body.get("path"):
        p = Path(body["path"])
        if index.is_network_path(p):
            raise HTTPException(400, "Network paths are not supported. Copy the file to this computer first.")
        if not p.is_file():
            raise HTTPException(404, "File not found")
        raw = p.read_bytes()
        name = p.name
    else:
        raw = (body.get("text") or "").encode("utf-8")
        name = body.get("filename", "import.bib")
    text = raw.decode("utf-8-sig", errors="replace")
    recs = bibio.parse_any(text, name)
    if not recs:
        raise HTTPException(400, "No references found in that file (is it BibTeX or RIS?)")
    coll = body.get("collection")
    if coll is None:
        coll = "Imported: " + Path(name).stem
    return import_records(recs, coll or None)


@router.post("/api/export")
def api_export(body: dict = Body(...)):
    """{format: 'bib'|'ris', doc_ids?: [...], collection_id?: n}. Returns the text; the page saves it
    (no server-side path: a request must never choose where the app writes)."""
    if body.get("doc_ids"):
        ids = [int(i) for i in body["doc_ids"]]
    elif body.get("collection_id"):
        ids = sorted(organize.doc_ids_in_collection(int(body["collection_id"])))
    else:
        ids = [r["id"] for r in db.q("SELECT id FROM documents ORDER BY id")]
    docs = [d for d in (db.get_doc(i) for i in ids) if d]
    _, tags = organize.doc_maps()
    fmt = body.get("format", "bib")
    text = bibio.to_ris(docs, tags) if fmt == "ris" else bibio.to_bibtex(docs, tags)
    return {"count": len(docs), "text": text}
