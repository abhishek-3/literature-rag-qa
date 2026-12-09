"""Reference Tracker local server: https://localhost:8765
Serves the Library app (/), the Word add-in (/addin/) and the JSON API (/api/...).
Listens on 127.0.0.1 only, so nothing on your network or the internet can reach it."""
import json
import logging
import os
import re
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles

import ask
import certs
import db
import engine
import index
import ai
import online
import organize
import styles
from config import ADDIN_DIR, DATA, SETTINGS, WEB_DIR, update_settings

app = FastAPI(title="Reference Tracker")
app.include_router(organize.router)
import bibapi  # noqa: E402
import dashboard  # noqa: E402
app.include_router(bibapi.router)
app.include_router(dashboard.router)
_tk_lock = threading.Lock()


@app.exception_handler(ai.NoKey)
@app.exception_handler(index.ReindexNeeded)
def _needs_user(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.exception_handler(ai.AIError)
def _ai_failed(request, exc):
    return JSONResponse({"detail": str(exc)}, status_code=429 if isinstance(exc, ai.DailyLimit) else 502)


def _own_hosts():
    ports = {str(SETTINGS["port"])}
    if os.environ.get("RT_HTTP_TEST"):
        ports.add(os.environ["RT_HTTP_TEST"])
    return {f"{h}:{p}" for h in ("localhost", "127.0.0.1") for p in ports}


@app.middleware("http")
async def _same_origin_only(request, call_next):
    """Any web page you visit can send requests to 127.0.0.1. Refuse them:
    Host must be this app (blocks DNS rebinding), and a browser Origin on a write must be this app
    (blocks cross-site requests). Non-browser callers (Word add-in pane, desktop window) are same-origin."""
    hosts = _own_hosts()
    if request.headers.get("host", "") not in hosts:
        return JSONResponse({"detail": "Unknown host."}, status_code=403)
    origin = request.headers.get("origin")
    if request.method not in ("GET", "HEAD", "OPTIONS") and origin is not None \
            and origin.split("://", 1)[-1] not in hosts:
        return JSONResponse({"detail": "Requests from other websites are not allowed."}, status_code=403)
    response = await call_next(request)
    if not request.url.path.startswith("/addin/"):  # Word shows the add-in in a frame; nothing else may be framed
        response.headers["X-Frame-Options"] = "DENY"  # a framing site could trick clicks that pass the Origin check
        response.headers["Content-Security-Policy"] = "frame-ancestors 'none'"
    return response


@app.middleware("http")
async def _log(request, call_next):
    resp = await call_next(request)
    if request.url.path.startswith(("/library", "/addin")):
        resp.headers["Cache-Control"] = "no-cache"  # always pick up app updates
    if not request.url.path.startswith("/api/status"):
        try:
            from config import DATA
            with open(DATA / "access.log", "a", encoding="utf-8") as f:
                f.write(f"{db.now():.0f} {request.method} {request.url.path} {resp.status_code} "
                        f"{request.headers.get('user-agent', '')[:80]}\n")
        except Exception:
            pass
    return resp


def _tk_dialog(kind):
    import tkinter as tk
    from tkinter import filedialog
    with _tk_lock:
        root = tk.Tk()
        root.withdraw()
        root.attributes("-topmost", True)
        try:
            if kind == "folder":
                return filedialog.askdirectory(parent=root, title="Choose a folder of PDFs (subfolders included)")
            return list(filedialog.askopenfilenames(parent=root, title="Choose PDF files",
                                                    filetypes=[("PDF files", "*.pdf")]))
        finally:
            root.destroy()


# ------------------------------------------------------------------ library
@app.get("/api/status")
def status():
    c = db.q("SELECT status, COUNT(*) n FROM documents GROUP BY status")
    return {"progress": index.PROGRESS, "counts": {r["status"]: r["n"] for r in c},
            "chunks": int(index.INDEX.mat.shape[0]), "index_loading": not index.READY.is_set(), "ai": ai.health(),
            "reindex_needed": index.REINDEX_NEEDED.is_set(),
            "open_requests": db.q("SELECT COUNT(*) n FROM requests WHERE status='open'", one=True)["n"],
            "received_requests": db.q("SELECT COUNT(*) n FROM requests WHERE status='received'", one=True)["n"]}


@app.post("/api/pick-folder")
def pick_folder(watch: bool = True):
    path = _tk_dialog("folder")
    if not path:
        return {"cancelled": True}
    return {"path": path, **index.add_folder(path, watch=watch)}


@app.post("/api/pick-files")
def pick_files():
    files = _tk_dialog("files")
    if not files:
        return {"cancelled": True}
    return index.add_paths(files)


@app.post("/api/add-path")
def add_path(body: dict = Body(...)):
    p = body.get("path", "").strip().strip('"')
    if index.is_network_path(p):
        raise HTTPException(400, "Network paths are not supported. Copy the PDFs to this computer first.")
    if not os.path.exists(p):
        raise HTTPException(404, "Path not found")
    if os.path.isdir(p):
        return index.add_folder(p, watch=body.get("watch", True), collections=body.get("collections", True))
    return index.add_paths([p])


UPLOAD_MAX = 50 * 1024 * 1024
UPLOAD_DIR = DATA / "papers"


def _safe_pdf_name(name: str) -> str:
    """Keep letters, digits, space, dot, dash, underscore; no folders; always ends in .pdf."""
    stem = re.sub(r"[^\w .-]", "_", Path(name or "").name)[:120].strip(" .") or "paper"
    stem = re.sub(r"\.pdf$", "", stem, flags=re.I) or "paper"
    return stem + ".pdf"


@app.post("/api/upload")
async def upload(request: Request, name: str = "paper.pdf"):
    """Raw PDF bytes in the body (browser file picker). Saved under DATA/papers, then indexed."""
    if int(request.headers.get("content-length") or 0) > UPLOAD_MAX:
        raise HTTPException(413, "PDF is larger than 50 MB.")
    data = bytearray()
    async for part in request.stream():
        data += part
        if len(data) > UPLOAD_MAX:
            raise HTTPException(413, "PDF is larger than 50 MB.")
    if not data.startswith(b"%PDF-"):
        raise HTTPException(400, "That file is not a PDF.")
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    fname = _safe_pdf_name(name)
    p = UPLOAD_DIR / fname
    n = 2
    while p.exists():
        p = UPLOAD_DIR / f"{fname[:-4]}_{n}.pdf"
        n += 1
    p.write_bytes(data)
    r = index.add_paths([str(p)])
    if r.get("duplicate") or r.get("error"):  # already in the library (keep the original) or unreadable
        p.unlink(missing_ok=True)
    return r


@app.post("/api/folders/collections")
def folder_collections(body: dict = Body(...)):
    """(Re)build collections from a watched folder's subfolder structure."""
    return index.collections_from_folder(body["path"])


@app.post("/api/rescan")
def rescan():
    return index.rescan()


@app.get("/api/folders")
def folders():
    return SETTINGS["watched_folders"]


@app.delete("/api/folders")
def remove_folder(body: dict = Body(...)):
    SETTINGS["watched_folders"] = [f for f in SETTINGS["watched_folders"] if f != body.get("path")]
    update_settings({"watched_folders": SETTINGS["watched_folders"]})
    return SETTINGS["watched_folders"]


@app.get("/api/documents")
def documents():
    rows = db.q("SELECT id, key, path, title, authors, year, journal, journal_abbrev, volume, issue, pages, doi, url, "
                "doc_type, has_pdf, status, error, n_pages, n_chunks, retracted, meta_source, publisher, added_at "
                "FROM documents ORDER BY added_at DESC")
    colls, tags = organize.doc_maps()
    out = []
    for r in rows:
        d = db.doc_dict(r)
        d["collections"] = colls.get(d["id"], [])
        d["tags"] = tags.get(d["id"], [])
        out.append(d)
    return out


@app.patch("/api/documents/{doc_id}")
def edit_document(doc_id: int, body: dict = Body(...)):
    fields = {k: v for k, v in body.items() if k in db.DOC_FIELDS}
    if fields:
        fields["meta_source"] = "manual"
        db.update_doc(doc_id, **fields)
    return db.get_doc(doc_id)


@app.post("/api/documents/{doc_id}/lookup-doi")
def lookup_doi(doc_id: int, body: dict = Body(...)):
    import metadata
    doi = body.get("doi")
    if not isinstance(doi, str) or not doi.strip():
        raise HTTPException(400, "Give a DOI.")
    md = metadata.crossref(doi.strip())
    if not md:
        raise HTTPException(404, "DOI not found on Crossref")
    db.update_doc(doc_id, **md)
    return db.get_doc(doc_id)


@app.delete("/api/documents/{doc_id}")
def delete_document(doc_id: int):
    """Removes the entry from the library. Your PDF file on disk is NOT touched."""
    db.delete_chunks(doc_id)
    index.INDEX.remove_doc(doc_id)
    db.x("DELETE FROM documents WHERE id=?", (doc_id,))
    for t in ("doc_collections", "doc_tags", "annotations"):
        db.x(f"DELETE FROM {t} WHERE doc_id=?", (doc_id,))
    return {"ok": True}


@app.post("/api/documents/{doc_id}/reindex")
def reindex(doc_id: int):
    db.update_doc(doc_id, status="queued")
    index.enqueue(doc_id)
    return {"ok": True}


@app.get("/api/documents/{doc_id}")
def get_document(doc_id: int):
    d = db.get_doc(doc_id)
    if not d:
        raise HTTPException(404)
    return d


@app.get("/api/documents/{doc_id}/pdf")
def get_pdf(doc_id: int):
    d = db.get_doc(doc_id)
    if not d or not d.get("path") or not os.path.exists(d["path"]):
        raise HTTPException(404, "PDF not found on disk")
    return FileResponse(d["path"], media_type="application/pdf")


@app.patch("/api/documents/{doc_id}/notes")
def set_notes(doc_id: int, body: dict = Body(...)):
    db.update_doc(doc_id, notes=body.get("notes", ""))
    return {"ok": True}


# ------------------------------------------------------------------ highlights & notes
@app.get("/api/documents/{doc_id}/annotations")
def doc_annotations(doc_id: int):
    return [dict(r) for r in db.q("SELECT * FROM annotations WHERE doc_id=? ORDER BY page, id", (doc_id,))]


@app.get("/api/annotations")
def all_annotations(q: str = ""):
    sql = ("SELECT a.*, d.title, d.authors, d.year FROM annotations a JOIN documents d ON d.id=a.doc_id ")
    args = ()
    if q:
        sql += "WHERE a.text LIKE ? OR a.note LIKE ? OR d.title LIKE ? "
        args = (f"%{q}%",) * 3
    return [dict(r) for r in db.q(sql + "ORDER BY a.created_at DESC LIMIT 500", args)]


COLORS = ("yellow", "green", "blue", "pink")  # the reader's highlight colours; used as a CSS class


@app.post("/api/annotations")
def add_annotation(body: dict = Body(...)):
    if body.get("color", "yellow") not in COLORS:
        raise HTTPException(400, "Unknown colour.")
    import json
    aid = db.x("INSERT INTO annotations(doc_id, page, rects, text, color, note, created_at) VALUES (?,?,?,?,?,?,?)",
               (int(body["doc_id"]), int(body["page"]), json.dumps(body.get("rects", [])), body.get("text", "")[:5000],
                body.get("color", "yellow"), body.get("note", ""), db.now()))
    return dict(db.q("SELECT * FROM annotations WHERE id=?", (aid,), one=True))


@app.patch("/api/annotations/{aid}")
def edit_annotation(aid: int, body: dict = Body(...)):
    if "color" in body and body["color"] not in COLORS:
        raise HTTPException(400, "Unknown colour.")
    for k in ("note", "color"):
        if k in body:
            db.x(f"UPDATE annotations SET {k}=? WHERE id=?", (body[k], aid))
    return {"ok": True}


@app.delete("/api/annotations/{aid}")
def delete_annotation(aid: int):
    db.x("DELETE FROM annotations WHERE id=?", (aid,))
    return {"ok": True}


@app.post("/api/documents/{doc_id}/open")
def open_pdf(doc_id: int):
    d = db.get_doc(doc_id)
    if not d or not d.get("path") or not os.path.exists(d["path"]):
        raise HTTPException(404, "PDF not found on disk")
    if not d["path"].lower().endswith(".pdf"):  # startfile would run a program
        raise HTTPException(400, "Only PDF files can be opened.")
    os.startfile(d["path"])
    return {"ok": True}


# ------------------------------------------------------------------ analysis (all local)
@app.post("/api/needs-citation")
def api_needs_citation(body: dict = Body(...)):
    return engine.needs_citation(body["text"])


@app.post("/api/search-local")
def api_search_local(body: dict = Body(...)):
    text = body["text"].strip()
    allowed = organize.doc_ids_in_collection(int(body["collection_id"])) if body.get("collection_id") else None
    return {"heuristic": engine.needs_citation_heuristic(text), "results": engine.local_search(text, allowed=allowed)}


def _ask_args(body):
    """(question, keyword arguments for ask.ask / ask.ask_stream), or HTTP 400."""
    question = str(body.get("question") or "").strip()
    if not question:
        raise HTTPException(400, "Question is empty.")
    if len(question) > 2000:
        raise HTTPException(400, "Question is too long (2000 characters at most).")
    raw = body.get("history") or []  # earlier turns of a chat: [{"q": ..., "a": ...}, ...], oldest first
    if not isinstance(raw, list) or not all(isinstance(t, dict) and isinstance(t.get("q"), str)
                                            and isinstance(t.get("a"), str) for t in raw):
        raise HTTPException(400, "history must be a list of {q, a} texts.")
    history = [(t["q"][:2000], t["a"][:4000]) for t in raw[-ask.HISTORY_TURNS:]]
    if body.get("doc_id") is not None:  # the reader's "Ask this paper"
        try:
            return question, {"allowed": {int(body["doc_id"])}, "history": history, "one_paper": True}
        except (TypeError, ValueError):
            raise HTTPException(400, "doc_id must be a number.")
    allowed = organize.doc_ids_in_collection(int(body["collection_id"])) if body.get("collection_id") else None
    return question, {"allowed": allowed, "history": history}


@app.post("/api/ask")
def api_ask(body: dict = Body(...)):
    question, scope = _ask_args(body)
    return ask.ask(question, **scope)


@app.post("/api/ask/stream")
def api_ask_stream(body: dict = Body(...)):
    """ask_stream's events as JSON lines, so a slow local model's answer shows while it is written."""
    question, scope = _ask_args(body)

    def lines():
        try:
            for ev in ask.ask_stream(question, **scope):
                yield json.dumps(ev) + "\n"
        except (ai.AIError, ai.NoKey, index.ReindexNeeded) as e:  # headers are sent: report the error in the stream
            yield json.dumps({"type": "error", "detail": str(e)}) + "\n"
        except Exception:
            logging.exception("ask stream failed")
            yield json.dumps({"type": "error", "detail": "Something went wrong while answering. See the log."}) + "\n"
    return StreamingResponse(lines(), media_type="application/x-ndjson")


@app.post("/api/client-log")
async def client_log(request: Request):
    """Startup/diagnostic messages from the Word panel (it runs inside Word where we can't see its console)."""
    from config import DATA
    raw = (await request.body())[:4000].decode("utf-8", "replace")
    with open(DATA / "client.log", "a", encoding="utf-8") as f:
        f.write(f"{db.now():.0f} {raw}\n")
    return {"ok": True}


@app.post("/api/scan")
def api_scan(body: dict = Body(...)):
    """Fast rules-only pass over a paragraph/chapter: which sentences likely need a citation."""
    import re
    import textutil
    cite_re = re.compile(r"\[\d+[^\]]*\]|\([A-Z][A-Za-z\-]+[^()]*\d{4}[a-z]?\)")
    out = []
    for para in re.split(r"[\r\n]+", body["text"]):
        for s in textutil.split_sentences(para):
            if len(s) < 25:
                continue
            h = engine.needs_citation_heuristic(s)
            out.append({"text": s, **h, "has_citation": bool(cite_re.search(s))})
    return {"sentences": out}


@app.post("/api/judge")
def api_judge(body: dict = Body(...)):
    if not SETTINGS["use_llm"]:
        return {"skipped": True}
    if body.get("chunk_id"):
        return engine.judge_chunk(body["text"], int(body["chunk_id"]), body.get("similarity", 0), body.get("evidence", ""))
    return online.judge_abstract(body["text"], body["item"])


# ------------------------------------------------------------------ online (keywords only)
@app.post("/api/online/keywords")
def api_keywords(body: dict = Body(...)):
    return {"query": online.keywords(body["text"])}


@app.post("/api/online/search")
def api_online(body: dict = Body(...)):
    return online.search(body["text"], body["query"])


@app.post("/api/import-online")
def import_online(body: dict = Body(...)):
    """Create a metadata-only library record from an online result so it can be cited."""
    d = body["doc"]
    ex = db.find_by_doi(d.get("doi"))
    if ex:
        return ex
    import json
    import secrets
    did = db.x("INSERT INTO documents(key, title, authors, year, journal, journal_abbrev, volume, issue, pages, doi, url, "
               "doc_type, abstract, has_pdf, status, retracted, meta_source, added_at) "
               "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,0,'metadata',?,?,?)",
               (secrets.token_hex(5), d.get("title"), json.dumps(d.get("authors") or []), d.get("year"),
                d.get("journal"), d.get("journal_abbrev"), d.get("volume"), d.get("issue"), d.get("pages"),
                d.get("doi"), d.get("oa_url") or d.get("url"), d.get("doc_type"), d.get("abstract"),
                d.get("retracted", 0), d.get("source", "online"), db.now()))
    return db.get_doc(did)


# ------------------------------------------------------------------ PDF requests
@app.get("/api/requests")
def get_requests():
    return [dict(r) for r in db.q("SELECT * FROM requests ORDER BY status, score DESC, created_at DESC")]


@app.post("/api/requests")
def add_request(body: dict = Body(...)):
    import json
    d = body["doc"]
    if d.get("doi") and db.q("SELECT id FROM requests WHERE lower(doi)=lower(?) AND status='open'", (d["doi"],), one=True):
        return {"ok": True, "duplicate": True}
    db.x("INSERT INTO requests(doi, title, authors, year, journal, url, for_text, score, status, created_at) "
         "VALUES (?,?,?,?,?,?,?,?, 'open', ?)",
         (d.get("doi"), d.get("title"), json.dumps(d.get("authors") or []), d.get("year"), d.get("journal"),
          online.web_url(d.get("oa_url")) or (f"https://doi.org/{d['doi']}" if d.get("doi") else ""),
          body.get("text", "")[:600], body.get("score", 0), db.now()))
    return {"ok": True}


@app.patch("/api/requests/{rid}")
def set_request(rid: int, body: dict = Body(...)):
    db.x("UPDATE requests SET status=? WHERE id=?", (body["status"], rid))
    return {"ok": True}


# ------------------------------------------------------------------ citations
@app.get("/api/styles")
def get_styles():
    return {"default": SETTINGS["default_style"], "styles": {k: v["name"] for k, v in styles.STYLES.items()}}


@app.post("/api/format")
def api_format(body: dict = Body(...)):
    style = body.get("style") or SETTINGS["default_style"]
    cits = body.get("citations")
    if not (isinstance(cits, list) and all(isinstance(c, list) and all(isinstance(k, str) for k in c) for c in cits)):
        raise HTTPException(400, "citations must be a list of lists of paper keys.")
    keys = {k for c in cits for k in c}
    docs = {k: db.get_doc_by_key(k) for k in keys}
    docs = {k: v for k, v in docs.items() if v}
    if docs:
        dashboard.log_citations(list(docs))
    out = styles.render(style, cits, docs)
    out["missing"] = sorted(keys - set(docs))
    out["retracted"] = [k for k, v in docs.items() if v.get("retracted")]
    return out


STARTUP_LNK = Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs/Startup/Reference Tracker.lnk"


def _public_settings():
    """Settings for the browser: each API key is replaced by a yes/no flag."""
    return {**{k: v for k, v in SETTINGS.items() if not k.endswith("_api_key")},
            **{k[:-len("_api_key")] + "_key_set": bool(v) for k, v in SETTINGS.items() if k.endswith("_api_key")},
            "gemini_key_set": bool(ai.api_key()), "start_with_windows": STARTUP_LNK.exists()}


@app.get("/api/settings")
def get_settings():
    return _public_settings()


@app.post("/api/start-with-windows")
def start_with_windows(body: dict = Body(...)):
    """Adds/removes a Startup-folder shortcut that runs the small launcher at sign-in. The launcher starts
    Reference Tracker automatically whenever Word opens the Reference Finder panel."""
    import shutil
    import subprocess
    import tempfile
    from config import ADDIN_DIR, launch_command
    if body.get("enabled"):
        cmd = launch_command("--launcher")
        args = " ".join(f'"{a}"' if " " in a or a.endswith(".py") else a for a in cmd[1:])
        tmp = Path(tempfile.gettempdir()) / "RT_startup.lnk"
        ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{tmp}');"
              f"$s.TargetPath='{cmd[0]}';$s.Arguments='{args}';"
              f"$s.WorkingDirectory='{Path(cmd[0]).parent}';"
              f"$s.IconLocation='{ADDIN_DIR / 'app.ico'}';$s.Save()")
        subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True, creationflags=0x08000000)
        shutil.move(str(tmp), str(STARTUP_LNK))
    elif STARTUP_LNK.exists():
        STARTUP_LNK.unlink()
    return {"start_with_windows": STARTUP_LNK.exists()}


@app.post("/api/settings")
def set_settings(body: dict = Body(...)):
    for k in [k for k in body if k.endswith("_api_key")]:
        if not (body[k] or "").strip():
            body.pop(k)  # an empty field means "keep the saved key"
    if any(index.is_network_path(f) for f in body.get("watched_folders") or []):
        raise HTTPException(400, "Network paths are not supported.")
    if "default_style" in body and body["default_style"] not in styles.STYLES:
        raise HTTPException(400, "Unknown citation style.")
    before = ai.embed_tag()
    try:
        update_settings(body)  # type-checks every value first
    except ValueError as e:
        raise HTTPException(400, str(e))
    SETTINGS["min_score"] = min(100, max(0, SETTINGS["min_score"]))
    if ai.embed_tag() != before:  # another search model: the stored vectors may no longer fit
        index.model_changed()
    return _public_settings()


@app.post("/api/reindex-all")
def reindex_all():
    """Re-embed every paper with the current model (needed once after the embedding model changes)."""
    if not ai.local() and not ai.api_key():
        raise ai.NoKey("Add your Gemini API key in Settings.")
    return {"queued": index.reindex_all()}


# ------------------------------------------------------------------ static
@app.get("/")
def root():
    return RedirectResponse("/library/")


app.mount("/library", StaticFiles(directory=WEB_DIR, html=True), name="library")
app.mount("/addin", StaticFiles(directory=ADDIN_DIR, html=True), name="addin")


@app.get("/ca.crt")
def ca():
    return FileResponse(Path(certs.CERT_DIR) / "ca.crt")


SHOW_WINDOW_HOOK = None  # set by desktop.py so a second launch brings the window forward


@app.post("/api/show-window")
def show_window():
    if SHOW_WINDOW_HOOK:
        SHOW_WINDOW_HOOK()
        return {"ok": True}
    return {"ok": False}


def _file_logging():
    """Send server/connection errors (e.g. failed HTTPS handshakes) to data/server.log."""
    import logging
    from config import DATA
    h = logging.FileHandler(DATA / "server.log", encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(name)s %(levelname)s %(message)s"))
    for name in ("uvicorn", "uvicorn.error", "asyncio"):
        lg = logging.getLogger(name)
        lg.addHandler(h)
        lg.setLevel(logging.WARNING if name == "asyncio" else logging.INFO)


def start_background():
    """Start indexer + HTTPS server in a background thread (used by the desktop app)."""
    _file_logging()
    crt, key = certs.ensure()
    index.start()
    dashboard.start_daily_backups()
    config = uvicorn.Config(app, host="127.0.0.1", port=SETTINGS["port"], ssl_certfile=crt, ssl_keyfile=key,
                            log_level="info", log_config=None, access_log=False)
    server = uvicorn.Server(config)
    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    return server


def main():
    crt, key = certs.ensure()
    index.start()
    dashboard.start_daily_backups()
    if os.environ.get("RT_HTTP_TEST"):  # developer testing only; Word itself requires HTTPS
        uvicorn.run(app, host="127.0.0.1", port=int(os.environ["RT_HTTP_TEST"]), log_level="warning")
        return
    uvicorn.run(app, host="127.0.0.1", port=SETTINGS["port"], ssl_certfile=crt, ssl_keyfile=key, log_level="warning")


if __name__ == "__main__":
    main()
