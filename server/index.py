"""In-memory vector index (loaded once from SQLite) + background PDF indexer.
Each PDF is read and embedded exactly once; identical files (same SHA-1) are skipped."""
import hashlib
import json
import os
import queue
import secrets
import threading
import time
import traceback
from pathlib import Path

import numpy as np

import db
import metadata
import ai
import textutil
from config import DATA, SETTINGS, save_settings

VECTOR_CACHE = DATA / "vectors.npz"  # copy of the search vectors: loads in ~1 s instead of reading them from the database


class VectorIndex:
    def __init__(self):
        self.lock = threading.RLock()
        self.ids = np.zeros(0, dtype=np.int64)
        self.doc_ids = np.zeros(0, dtype=np.int64)
        self.mat = np.zeros((0, 768), dtype=np.float32)
        self._changes = 0  # counts add/remove_doc, so a cache written meanwhile is known to be stale

    def load(self):
        """Fill the index from the database, or from the vector cache when it still matches. Returns "cache" or "db"."""
        # own read-only connection (WAL allows it), so the app's database stays free while 1 GB of vectors loads
        import sqlite3
        from config import DB_PATH
        con = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        # read under the lock: a paper the worker stores meanwhile would be missing from the rows and then wiped
        with self.lock:
            try:
                # which vectors the library holds: the passages of ready papers, and the model that made them
                # (a re-index can reuse the same passage ids, so the model is part of it)
                n, total, top = con.execute("SELECT count(*), total(c.id), max(c.id) FROM chunks c "
                                            "JOIN documents d ON d.id=c.doc_id WHERE d.status='ready'").fetchone()
                key = f"{library_tag()}|{n}|{int(total)}|{top}"
                if self._read_cache(key):
                    return "cache"
                rows = con.execute("SELECT c.id, c.doc_id, c.emb FROM chunks c JOIN documents d ON d.id=c.doc_id "
                                   "WHERE d.status='ready'").fetchall()
            finally:
                con.close()
            if rows:
                self.ids = np.fromiter((r["id"] for r in rows), dtype=np.int64, count=len(rows))
                self.doc_ids = np.fromiter((r["doc_id"] for r in rows), dtype=np.int64, count=len(rows))
                # one contiguous buffer instead of thousands of small arrays: much faster start-up
                self.mat = np.frombuffer(b"".join(r["emb"] for r in rows), dtype=np.float32).reshape(len(rows), -1).copy()
            else:  # not __init__(): that would replace the lock while it is held
                self.ids = np.zeros(0, dtype=np.int64)
                self.doc_ids = np.zeros(0, dtype=np.int64)
                self.mat = np.zeros((0, 768), dtype=np.float32)
            ids, doc_ids, mat, changes = self.ids, self.doc_ids, self.mat, self._changes
        if len(ids):
            self._write_cache(key, ids, doc_ids, mat)  # outside the lock: the worker need not wait for the disk
            with self.lock:
                if self._changes != changes:  # a paper was stored or removed while the cache was written
                    VECTOR_CACHE.unlink(missing_ok=True)
        return "db"

    def _read_cache(self, key) -> bool:
        try:
            with np.load(VECTOR_CACHE) as f:
                if str(f["key"]) != key:
                    return False
                self.ids, self.doc_ids = f["ids"], f["doc_ids"]
                self.mat = f["mat"].astype(np.float32)
            return True
        except Exception:  # no cache yet, or a damaged one: the database is the source of truth
            return False

    @staticmethod
    def _write_cache(key, ids, doc_ids, mat):
        # half precision: half the disk and load time, and cosine scores change only in the 3rd decimal
        tmp = VECTOR_CACHE.with_suffix(".tmp")
        try:
            with open(tmp, "wb") as f:
                np.savez(f, key=np.array(key), ids=ids, doc_ids=doc_ids, mat=mat.astype(np.float16))
            os.replace(tmp, VECTOR_CACHE)  # a crash mid-write never leaves a half-written cache
        except Exception:
            traceback.print_exc()  # the cache only speeds up start-up

    def _changed(self):
        # SQLite reuses the highest ids after a delete, so the cache's key alone could miss a replaced paper
        self._changes += 1
        VECTOR_CACHE.unlink(missing_ok=True)

    def add(self, doc_id, chunk_ids, vecs):
        with self.lock:
            self._changed()
            self.ids = np.concatenate([self.ids, np.asarray(chunk_ids, dtype=np.int64)])
            self.doc_ids = np.concatenate([self.doc_ids, np.full(len(chunk_ids), doc_id, dtype=np.int64)])
            self.mat = vecs if self.mat.shape[0] == 0 else np.vstack([self.mat, vecs])

    def remove_doc(self, doc_id):
        with self.lock:
            self._changed()
            keep = self.doc_ids != doc_id
            self.ids, self.doc_ids, self.mat = self.ids[keep], self.doc_ids[keep], self.mat[keep]

    def search(self, qv, k=60, allowed=None):
        """Best k (chunk id, doc id, cosine); allowed: optional set of doc ids to search within."""
        READY.wait(120)  # the app answers immediately at start-up; searches wait for the index to finish loading
        if REINDEX_NEEDED.is_set():
            raise ReindexNeeded("Your library was indexed with a different AI model. Click Re-index library in Settings.")
        with self.lock:
            if self.mat.shape[0] == 0:
                return []
            sims = self.mat @ qv
            if allowed is not None:  # filter before ranking: a paper's passages are rarely in the library-wide top k
                sims[~np.isin(self.doc_ids, np.fromiter(allowed, dtype=np.int64))] = -np.inf
            k = min(k, sims.shape[0])
            top = np.argpartition(-sims, k - 1)[:k]
            top = top[np.argsort(-sims[top])]
            return [(int(self.ids[i]), int(self.doc_ids[i]), float(sims[i])) for i in top if sims[i] > -np.inf]


class ReindexNeeded(RuntimeError):
    """Stored vectors come from another embedding model; mixing them would give meaningless scores."""


INDEX = VectorIndex()
READY = threading.Event()
REINDEX_NEEDED = threading.Event()


def library_tag():
    """The model that built the stored vectors; a library without a tag was built by the earlier all-local version."""
    return db.get_meta("embed_model") or ai.LEGACY_LOCAL_TAG


def check_model():
    """Record the embedding model on a fresh library; flag a library built with a different one."""
    with INDEX.lock:  # _process checks the tag and stores a paper under this lock: no switch in between
        if not db.q("SELECT 1 FROM chunks LIMIT 1", one=True):
            db.set_meta("embed_model", ai.embed_tag())
        if library_tag() == ai.embed_tag():
            REINDEX_NEEDED.clear()
        else:
            REINDEX_NEEDED.set()


def model_changed():
    """After Settings switch the AI provider or search model: block or unblock search to match the index."""
    check_model()
    if not REINDEX_NEEDED.is_set() and INDEX.mat.shape[0] == 0:  # its vectors were never loaded at start
        threading.Thread(target=INDEX.load, daemon=True).start()


def reindex_all():
    """Drop every stored vector and queue each PDF again with the current model. PDFs and details are kept."""
    with INDEX.lock:
        db.x("DELETE FROM chunks")
        db.x("INSERT INTO chunks_fts(chunks_fts) VALUES('delete-all')")
        db.set_meta("embed_model", ai.embed_tag())
        VECTOR_CACHE.unlink(missing_ok=True)  # every vector is about to be replaced
        INDEX.ids = np.zeros(0, dtype=np.int64)
        INDEX.doc_ids = np.zeros(0, dtype=np.int64)
        INDEX.mat = np.zeros((0, ai.DIM), dtype=np.float32)
        REINDEX_NEEDED.clear()
    ids = [r["id"] for r in db.q("SELECT id FROM documents WHERE has_pdf=1 AND status IN ('ready','error')")]
    for did in ids:
        db.update_doc(did, status="queued", n_chunks=0)
        enqueue(did)
    return len(ids)

PROGRESS = {"queued": 0, "done": 0, "failed": 0, "current": "", "running": False, "last_error": ""}
_q: "queue.Queue[int]" = queue.Queue()


def sha1_file(p: Path) -> str:
    h = hashlib.sha1()
    with open(p, "rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            h.update(block)
    return h.hexdigest()


_path_cache = {}  # path -> (mtime, size, doc_id): avoids re-hashing unchanged files on every rescan


def add_file(p: Path):
    """Register a PDF. Returns (status, doc_id); status 'added' | 'duplicate' | 'moved' | 'error'."""
    try:
        st = p.stat()
        hit = _path_cache.get(str(p))
        if hit and hit[:2] == (st.st_mtime, st.st_size):
            return "duplicate", hit[2]
        sha = sha1_file(p)
    except Exception:
        return "error", None
    ex = db.q("SELECT id, path, status FROM documents WHERE sha1=?", (sha,), one=True)
    if ex:
        _path_cache[str(p)] = (st.st_mtime, st.st_size, ex["id"])
        if ex["path"] != str(p) and not Path(ex["path"] or "").exists():
            db.update_doc(ex["id"], path=str(p))
            return "moved", ex["id"]
        return "duplicate", ex["id"]
    did = db.x("INSERT INTO documents(key, path, sha1, title, status, has_pdf, added_at, authors) "
               "VALUES (?,?,?,?, 'queued', 1, ?, '[]')",
               (secrets.token_hex(5), str(p), sha, p.stem, db.now()))
    _path_cache[str(p)] = (st.st_mtime, st.st_size, did)
    enqueue(did)
    return "added", did


def _pdfs(p: Path):
    if p.is_dir():
        return [f for f in p.rglob("*") if f.suffix.lower() == ".pdf" and f.is_file()]
    return [p] if p.suffix.lower() == ".pdf" else []


def is_network_path(p) -> bool:
    """A network share (two leading slashes): opening it can send your Windows login hash to that server."""
    return str(p).strip().strip('"').startswith(("\\\\", "//"))


def add_paths(paths, collections_root=None):
    """collections_root: a folder path; each PDF is filed into a collection mirroring its subfolder."""
    import organize
    stats = {"added": 0, "duplicate": 0, "moved": 0, "error": 0}
    for p in paths:
        p = Path(p)
        for f in _pdfs(p):
            status, did = add_file(f)
            stats[status] += 1
            if did and collections_root:
                root = Path(collections_root)
                parts = [root.name] + list(f.parent.relative_to(root).parts)
                organize.add_to_collection(did, organize.ensure_collection_path(parts))
    return stats


def add_folder(path: str, watch=True, collections=True):
    if watch and path not in SETTINGS["watched_folders"]:
        SETTINGS["watched_folders"].append(path)
        save_settings(SETTINGS)
    if collections:
        SETTINGS.setdefault("collection_folders", [])
        if path not in SETTINGS["collection_folders"]:
            SETTINGS["collection_folders"].append(path)
            save_settings(SETTINGS)
    return add_paths([path], collections_root=path if collections else None)


def collections_from_folder(path: str):
    SETTINGS.setdefault("collection_folders", [])
    if path not in SETTINGS["collection_folders"]:
        SETTINGS["collection_folders"].append(path)
        save_settings(SETTINGS)
    return add_paths([path], collections_root=path)


def rescan():
    stats = {"added": 0, "duplicate": 0, "moved": 0, "error": 0}
    cf = set(SETTINGS.get("collection_folders", []))
    for f in SETTINGS["watched_folders"]:
        if os.path.isdir(f):
            r = add_paths([f], collections_root=f if f in cf else None)
            for k in stats:
                stats[k] += r[k]
    return stats


def enqueue(doc_id):
    PROGRESS["queued"] += 1
    _q.put(doc_id)


def _process(doc_id):
    d = db.get_doc(doc_id)
    if not d:
        return
    db.update_doc(doc_id, status="indexing", error=None)
    PROGRESS["current"] = Path(d["path"]).name
    pages, meta, first, front_text, n = textutil.extract_pages(d["path"])
    if d.get("meta_source") in ("import", "manual"):
        # details came from your BibTeX/RIS or were edited by you: only fill fields that are still empty
        md = metadata.resolve(meta, first, front_text, d["path"],
                              online=SETTINGS["fetch_metadata_online"] and not d.get("doi"))
        md = {k: v for k, v in md.items() if k != "meta_source" and not d.get(k)}
    else:
        md = metadata.resolve(meta, first, front_text, d["path"], online=SETTINGS["fetch_metadata_online"])
    chunks = textutil.make_chunks(pages)
    if not chunks:
        raise RuntimeError("No readable text (scanned image PDF? needs OCR)")
    tag = ai.embed_tag()
    vecs = ai.embed([c[1] for c in chunks], "document")
    with INDEX.lock:  # reindex_all changes the library's model under this lock
        if ai.embed_tag() != tag or library_tag() != tag:
            # the AI provider changed while this PDF was embedded: its vectors would not match the library's
            db.update_doc(doc_id, status="queued")
            enqueue(doc_id)
            return
        db.delete_chunks(doc_id)
        INDEX.remove_doc(doc_id)
        ids = db.insert_chunks(doc_id, [(pg, t, vecs[i].tobytes()) for i, (pg, t) in enumerate(chunks)])
        INDEX.add(doc_id, ids, vecs)
        now_doc = db.get_doc(doc_id) or d  # details may have been imported/edited while this PDF was being read
        if now_doc.get("meta_source") in ("import", "manual"):
            md = {k: v for k, v in md.items() if k != "meta_source" and not now_doc.get(k)}
        # 'ready' inside the lock: INDEX.load reads only ready papers, and must not drop one already added
        db.update_doc(doc_id, **md, n_pages=n, n_chunks=len(ids), status="ready")
    if md.get("doi"):
        db.x("UPDATE requests SET status='received', doc_id=? WHERE lower(doi)=lower(?) AND status='open'",
             (doc_id, md["doi"]))
        # a metadata-only record (cited from online search) now has a PDF: merge into it
        stub = db.q("SELECT id, key FROM documents WHERE lower(doi)=lower(?) AND has_pdf=0", (md["doi"],), one=True)
        if stub:
            db.x("DELETE FROM documents WHERE id=?", (doc_id,))
            db.update_doc(stub["id"], path=d["path"], sha1=d["sha1"], has_pdf=1, status="ready",
                          n_pages=n, n_chunks=len(ids))
            db.x("UPDATE chunks SET doc_id=? WHERE doc_id=?", (stub["id"], doc_id))
            INDEX.load()


def _worker():
    while True:
        doc_id = _q.get()
        # Gemini with no key yet, or the library waits for a re-index with another model: papers wait in the queue
        while REINDEX_NEEDED.is_set() or not (ai.local() or ai.api_key()):
            time.sleep(2)
        PROGRESS["running"] = True
        try:
            _process(doc_id)
            PROGRESS["done"] += 1
        except ai.DailyLimit as e:  # not the paper's fault: keep it queued and try again in an hour
            PROGRESS["last_error"] = f"{e}"
            db.update_doc(doc_id, status="queued", error="Waiting for Gemini's daily limit to reset.")
            time.sleep(3600)
            _q.put(doc_id)
        except Exception as e:
            PROGRESS["failed"] += 1
            PROGRESS["last_error"] = f"{e}"
            db.update_doc(doc_id, status="error", error=str(e)[:500])
            traceback.print_exc()
        finally:
            PROGRESS["current"] = ""
            if _q.empty():
                PROGRESS["running"] = False


def start():
    """Load the index in the background so the app (and the Word panel) can answer right away.
    PDFs interrupted by a crash or shutdown ('indexing') are queued again and finish on their own."""
    def boot():
        try:
            check_model()
            if not REINDEX_NEEDED.is_set():  # old-model vectors are never loaded
                INDEX.load()
        finally:
            READY.set()
        for r in db.q("SELECT id FROM documents WHERE status IN ('queued','indexing') AND has_pdf=1"):
            enqueue(r["id"])
        threading.Thread(target=_worker, daemon=True).start()
        if SETTINGS.get("rescan_on_start"):
            threading.Thread(target=rescan, daemon=True).start()
    threading.Thread(target=boot, daemon=True).start()
