"""SQLite storage: documents, text chunks (+ embeddings), full-text index, PDF requests."""
import json
import re
import sqlite3
import threading
import time

from config import DB_PATH

_lock = threading.RLock()
_conn = sqlite3.connect(DB_PATH, check_same_thread=False)
_conn.row_factory = sqlite3.Row
_conn.execute("PRAGMA journal_mode=WAL")
_conn.execute("PRAGMA synchronous=NORMAL")

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY,
    key TEXT UNIQUE,
    path TEXT,
    sha1 TEXT UNIQUE,
    title TEXT, authors TEXT, year INTEGER,
    journal TEXT, journal_abbrev TEXT, volume TEXT, issue TEXT, pages TEXT,
    publisher TEXT, doi TEXT, url TEXT, doc_type TEXT, abstract TEXT,
    has_pdf INTEGER DEFAULT 1,
    status TEXT DEFAULT 'queued',
    error TEXT,
    n_pages INTEGER DEFAULT 0, n_chunks INTEGER DEFAULT 0,
    retracted INTEGER DEFAULT 0,
    meta_source TEXT,
    added_at REAL
);
CREATE INDEX IF NOT EXISTS idx_doc_doi ON documents(doi);
CREATE TABLE IF NOT EXISTS chunks (
    id INTEGER PRIMARY KEY,
    doc_id INTEGER,
    page INTEGER,
    text TEXT,
    emb BLOB
);
CREATE INDEX IF NOT EXISTS idx_chunk_doc ON chunks(doc_id);
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(text, content='chunks', content_rowid='id');
CREATE TABLE IF NOT EXISTS requests (
    id INTEGER PRIMARY KEY,
    doi TEXT, title TEXT, authors TEXT, year INTEGER, journal TEXT, url TEXT,
    for_text TEXT, score REAL,
    status TEXT DEFAULT 'open',
    doc_id INTEGER,
    created_at REAL
);
"""
SCHEMA += """
CREATE TABLE IF NOT EXISTS annotations (
    id INTEGER PRIMARY KEY,
    doc_id INTEGER,
    page INTEGER,
    rects TEXT,          -- JSON [[x,y,w,h], ...] as fractions of page width/height
    text TEXT,
    color TEXT DEFAULT 'yellow',
    note TEXT DEFAULT '',
    created_at REAL
);
CREATE INDEX IF NOT EXISTS idx_ann_doc ON annotations(doc_id);
CREATE TABLE IF NOT EXISTS collections (
    id INTEGER PRIMARY KEY, name TEXT, parent_id INTEGER, created_at REAL
);
CREATE TABLE IF NOT EXISTS doc_collections (
    doc_id INTEGER, collection_id INTEGER, PRIMARY KEY (doc_id, collection_id)
);
CREATE TABLE IF NOT EXISTS tags (
    id INTEGER PRIMARY KEY, name TEXT UNIQUE COLLATE NOCASE, color TEXT DEFAULT ''
);
CREATE TABLE IF NOT EXISTS doc_tags (
    doc_id INTEGER, tag_id INTEGER, PRIMARY KEY (doc_id, tag_id)
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""
with _lock:
    _conn.executescript(SCHEMA)
    cols = [r[1] for r in _conn.execute("PRAGMA table_info(documents)")]
    if "notes" not in cols:
        _conn.execute("ALTER TABLE documents ADD COLUMN notes TEXT DEFAULT ''")
    _conn.commit()

DOC_FIELDS = ["title", "authors", "year", "journal", "journal_abbrev", "volume", "issue",
              "pages", "publisher", "doi", "url", "doc_type", "abstract"]


def q(sql, args=(), one=False):
    with _lock:
        cur = _conn.execute(sql, args)
        rows = cur.fetchall()
    return (rows[0] if rows else None) if one else rows


def x(sql, args=()):
    with _lock:
        cur = _conn.execute(sql, args)
        _conn.commit()
        return cur.lastrowid


def many(sql, rows):
    with _lock:
        _conn.executemany(sql, rows)
        _conn.commit()


def doc_dict(row) -> dict:
    d = dict(row)
    try:
        d["authors"] = json.loads(d.get("authors") or "[]")
    except Exception:
        d["authors"] = []
    return d


def get_doc(doc_id):
    r = q("SELECT * FROM documents WHERE id=?", (doc_id,), one=True)
    return doc_dict(r) if r else None


def get_doc_by_key(key):
    r = q("SELECT * FROM documents WHERE key=?", (key,), one=True)
    return doc_dict(r) if r else None


def find_by_doi(doi):
    if not doi:
        return None
    r = q("SELECT * FROM documents WHERE lower(doi)=lower(?) ORDER BY has_pdf DESC LIMIT 1", (doi,), one=True)
    return doc_dict(r) if r else None


def _year(v):
    """'2021', 2021, '2021a', '2021-05-03' -> 2021; anything else -> None."""
    m = re.match(r"\s*(\d{4})", str(v)) if v not in (None, "") else None
    return int(m.group(1)) if m else None


def update_doc(doc_id, **fields):
    if "authors" in fields and not isinstance(fields["authors"], str):
        fields["authors"] = json.dumps(fields["authors"])
    if "year" in fields:  # the column is INTEGER, but SQLite would still store any text given
        fields["year"] = _year(fields["year"])
    cols = ", ".join(f"{k}=?" for k in fields)
    x(f"UPDATE documents SET {cols} WHERE id=?", (*fields.values(), doc_id))


def insert_chunks(doc_id, items):
    """items: list of (page, text, emb_bytes)"""
    with _lock:
        cur = _conn.cursor()
        ids = []
        for page, text, emb in items:
            cur.execute("INSERT INTO chunks(doc_id, page, text, emb) VALUES (?,?,?,?)", (doc_id, page, text, emb))
            cid = cur.lastrowid
            cur.execute("INSERT INTO chunks_fts(rowid, text) VALUES (?,?)", (cid, text))
            ids.append(cid)
        _conn.commit()
    return ids


def delete_chunks(doc_id):
    with _lock:
        rows = _conn.execute("SELECT id, text FROM chunks WHERE doc_id=?", (doc_id,)).fetchall()
        for r in rows:
            _conn.execute("INSERT INTO chunks_fts(chunks_fts, rowid, text) VALUES('delete', ?, ?)", (r["id"], r["text"]))
        _conn.execute("DELETE FROM chunks WHERE doc_id=?", (doc_id,))
        _conn.commit()


def get_meta(key):
    r = q("SELECT value FROM meta WHERE key=?", (key,), one=True)
    return r["value"] if r else None


def set_meta(key, value):
    x("INSERT INTO meta(key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value", (key, value))


def now():
    return time.time()
