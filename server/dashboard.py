"""Home dashboard data, a log of papers you cite in Word, and automatic library backups."""
import json
import os
import re
import threading
import time
from datetime import datetime

from fastapi import APIRouter

import db
from config import DATA, DB_PATH

router = APIRouter()
BACKUPS = DATA / "backups"
KEEP = 7

with db._lock:
    db._conn.execute("CREATE TABLE IF NOT EXISTS cite_log (key TEXT PRIMARY KEY, first_at REAL, last_at REAL)")
    db._conn.commit()


def log_citations(keys):
    t = db.now()
    with db._lock:
        db._conn.executemany("INSERT INTO cite_log(key, first_at, last_at) VALUES (?,?,?) "
                             "ON CONFLICT(key) DO UPDATE SET last_at=excluded.last_at", [(k, t, t) for k in keys])
        db._conn.commit()


def _brief(r):
    a = json.loads(r["authors"] or "[]")
    first = a[0]["family"] if a else ""
    return {"id": r["id"], "title": r["title"], "year": r["year"], "journal": r["journal_abbrev"] or r["journal"],
            "authors": (first + (" et al." if len(a) > 2 else f" & {a[1]['family']}" if len(a) == 2 else "")) if a else "",
            "has_pdf": r["has_pdf"], "status": r["status"]}


def _norm(t):
    return re.sub(r"[^a-z0-9]", "", re.sub(r"<[^>]+>", "", (t or "").lower()))


@router.get("/api/dashboard")
def dashboard():
    one = lambda sql: db.q(sql, one=True)["n"]
    docs = db.q("SELECT id, title, authors, year, journal, journal_abbrev, has_pdf, status, doi, meta_source, retracted, "
                "added_at FROM documents")
    ready = [d for d in docs if d["status"] == "ready"]
    highlighted = one("SELECT COUNT(DISTINCT doc_id) n FROM annotations")
    groups = {}
    for d in docs:
        k = _norm(d["title"])
        if len(k) > 25:
            groups.setdefault(k, []).append(d["id"])
    dups = [i for g in groups.values() if len(g) > 1 for i in g]
    week = db.now() - 7 * 86400
    recent = sorted(docs, key=lambda d: d["added_at"] or 0, reverse=True)[:6]
    hl = db.q("SELECT a.id, a.doc_id, a.page, a.text, a.note, a.color, a.created_at, d.title FROM annotations a "
              "JOIN documents d ON d.id=a.doc_id ORDER BY a.created_at DESC LIMIT 5")
    cited = db.q("SELECT d.id, d.title, d.authors, d.year, d.journal, d.journal_abbrev, d.has_pdf, d.status, c.last_at "
                 "FROM cite_log c JOIN documents d ON d.key=c.key ORDER BY c.last_at DESC")
    reqs = db.q("SELECT id, title, year, journal, score, status FROM requests WHERE status IN ('open','received') "
                "ORDER BY status='received' DESC, score DESC LIMIT 4")
    return {
        "totals": {
            "papers": len(docs), "ready": len(ready), "no_pdf": sum(1 for d in docs if not d["has_pdf"]),
            "added_week": sum(1 for d in docs if (d["added_at"] or 0) > week),
            "passages": one("SELECT COUNT(*) n FROM chunks"),
            "collections": one("SELECT COUNT(*) n FROM collections"), "tags": one("SELECT COUNT(*) n FROM tags"),
            "highlights": one("SELECT COUNT(*) n FROM annotations"),
            "notes": one("SELECT COUNT(*) n FROM documents WHERE IFNULL(notes,'')<>''"),
            "highlighted_papers": highlighted, "cited": len(cited),
            "open_requests": one("SELECT COUNT(*) n FROM requests WHERE status='open'"),
            "received_requests": one("SELECT COUNT(*) n FROM requests WHERE status='received'"),
        },
        "recent": [_brief(d) for d in recent],
        "cited": [{**_brief(d), "last_at": d["last_at"]} for d in cited[:6]],
        "highlights": [dict(h) for h in hl],
        "requests": [dict(r) for r in reqs],
        "health": {
            "retracted": [d["id"] for d in docs if d["retracted"]],
            "errors": [d["id"] for d in docs if d["status"] == "error"],
            "check_details": [d["id"] for d in docs if d["meta_source"] == "pdf"],
            "no_doi": [d["id"] for d in docs if not d["doi"]],
            "duplicates": dups,
            "no_pdf": [d["id"] for d in docs if not d["has_pdf"]],
        },
    }


# ------------------------------------------------------------------ backups
_backup_lock = threading.Lock()
# your own work only; the search index (passages + embeddings, ~1 GB) is rebuilt from the PDFs if ever needed
BACKUP_TABLES = ["documents", "collections", "doc_collections", "tags", "doc_tags", "annotations", "requests", "cite_log"]


def backup_now():
    with _backup_lock:
        BACKUPS.mkdir(parents=True, exist_ok=True)
        dest = BACKUPS / f"library-{datetime.now():%Y-%m-%d}.db"
        tmp = BACKUPS / f"{dest.stem}.{os.getpid()}.tmp"
        tmp.unlink(missing_ok=True)
        with db._lock:
            db._conn.execute("ATTACH DATABASE ? AS bk", (str(tmp),))
            try:
                for t in BACKUP_TABLES:
                    db._conn.execute(f"CREATE TABLE bk.{t} AS SELECT * FROM main.{t}")
                db._conn.commit()
            finally:
                db._conn.execute("DETACH DATABASE bk")
        os.replace(tmp, dest)
    for old in sorted(BACKUPS.glob("library-*.db"), reverse=True)[KEEP:]:
        old.unlink(missing_ok=True)
    return dest


def _list():
    return [{"name": p.name, "time": p.stat().st_mtime, "size": p.stat().st_size}
            for p in sorted(BACKUPS.glob("library-*.db"), reverse=True)] if BACKUPS.exists() else []


def start_daily_backups():
    def loop():
        time.sleep(90)  # let the app settle first
        while True:
            try:
                if not (BACKUPS / f"library-{datetime.now():%Y-%m-%d}.db").exists() and DB_PATH.exists():
                    backup_now()
            except Exception as e:
                print("backup failed:", e)
            time.sleep(3600)
    threading.Thread(target=loop, daemon=True).start()


@router.get("/api/backups")
def list_backups():
    return {"folder": str(BACKUPS), "backups": _list()}


@router.post("/api/backups")
def make_backup():
    return {"path": str(backup_now()), "backups": _list()}


@router.post("/api/backups/open")
def open_backups():
    BACKUPS.mkdir(parents=True, exist_ok=True)
    os.startfile(str(BACKUPS))
    return {"ok": True}
