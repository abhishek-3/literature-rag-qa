# Architecture: slice 1 (Ask + Gemini only + public install)

## Stack: keep what exists

| layer | choice | why |
|---|---|---|
| server | FastAPI + uvicorn (existing `server/`) | already works; 37 routes |
| storage | SQLite, WAL, FTS5 (existing `server/db.py`) | one user, one file, no server to run |
| vectors | NumPy matrix in memory (existing `server/index.py`) | exact search; 237k chunks already proven |
| PDF text | PyMuPDF (existing `server/textutil.py`) | already works |
| AI | Gemini through `google-genai`, user's own key | user decision: Gemini only. Replaces Ollama |
| desktop | pywebview + tray (existing) | already works |
| Word | Office add-in (existing `addin/`) | already works |
| web UI | plain HTML/CSS/JS (existing `web/`) | no build step; keep |

No new framework. No FAISS in the app (NumPy already does exact search). No Streamlit in the app.

## Where the code lives

The public repo is `literature-rag-qa`. It gets a COPY of the tracker's code:
`server/`, `web/`, `addin/`, and the setup scripts. Never copied: `data/`, `.venv/`,
`build_out/`, logs, `fix_report.txt`.

The live app in the original reference tracker folder (1,088 papers, 1.2 GB) is NOT edited
in slice 1. All work and tests use the copy, with `RT_DATA` pointing at a test folder.

The Streamlit + FAISS prototype moves to `prototype/` unchanged, with its tests.
It stays because the resume line names FAISS, Streamlit and a top-3 hit rate.

## Changes

### 1. `server/ai.py` replaces `server/ollama.py`

Same three functions, so callers barely change:

```
embed(texts, kind="document"|"query") -> float32 [n, 768], unit length
chat_json(system, user, schema, max_tokens) -> dict
chat_text(system, user, max_tokens) -> str          (new, for Ask)
health() -> {"ok", "key_set", "error"}
```

- Embedding model: a Gemini embedding model with `output_dimensionality=768`, task type
  `RETRIEVAL_DOCUMENT` / `RETRIEVAL_QUERY`. 768 keeps `VectorIndex` and stored vectors the same shape.
  Verify the model name with `client.models.list()` at build time; names are retired often.
- LLM: `gemini-3.5-flash-lite`, temperature 0 (proven in the prototype on 2026-12-07).
- Batches of at most 100 texts; on 429 or 503 wait and retry with backoff, at most 5 tries,
  then raise a clear error. The indexer already marks the paper `error` and moves on.
- Callers to update: `index.py`, `engine.py`, `online.py`, `app.py` (status), `desktop.py`
  (`ensure_ollama` is deleted), `start.bat` (no `ollama serve`).

### 2. Key handling

- Setting `gemini_api_key` in `data/settings.json` (outside the repo), or env `GEMINI_API_KEY`.
- `GET /api/settings` never returns the key: it returns `gemini_key_set: true|false`.
- The key is never logged (`_log` middleware, `client.log`, `server.log`).
- No key set: every AI route returns 409 with "Add your Gemini key in Settings". The Library still works.

### 3. Which model made the vectors

New table:

```sql
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
-- row: ('embed_model', '<model name>:768')
```

On start: if chunks exist and `embed_model` differs from the current model, search is disabled
and the app shows "Re-index needed" with one button that queues every paper again.
Vectors from two models are never mixed (their similarities are meaningless together).

### 4. Ask

`server/ask.py`:

```
ask(question, allowed=None, k=6) -> {"answer", "cited": [...], "sources": [...]}
```

- Retrieval: reuse `INDEX.search` + the FTS backup from `engine.local_search`; keep the best
  2 chunks per paper, 6 chunks total. Extract the shared candidate step into one function used
  by both `local_search` and `ask`; do not duplicate it.
- Prompt, `[S1]` labels, `cite()` mapping, refusal when nothing valid is cited: port from
  `prototype/rag/answer.py` with its tests. Each cited item carries
  `doc` (`engine.public_doc`), `page`, `chunk_id`, `text`.
- Route: `POST /api/ask {question, collection_id?}` -> the dict above.
- UI: new tab `#tab-ask` in `web/index.html` + code in `web/app.js`: question box, answer
  rendered with `textContent` (never `innerHTML`), source cards that open the reader at the
  page, and "Cite" using the existing format route. Collection filter reuses the Find-references one.

### 5. Upload

`POST /api/upload` (multipart, PDFs only, size cap 50 MB each): saves into `DATA/papers/`
(a watched folder created on first use) and calls `index.add_file`. Reject non-PDF by
magic bytes `%PDF`, sanitise the file name, never write outside `DATA/papers/`.
The existing drop handler in `web/ux.js` calls it when no file path is available.

### 6. Scores need recalibration

`engine._CAL_X` maps cosine to "similarity %" and was tuned for nomic-embed-text. Gemini
embeddings have a different cosine range. Measure unrelated / same-topic / paraphrase /
verbatim pairs on the test library and set new anchors, or the 50% cut-off hides everything
or nothing.

### 7. Public install

- `.gitignore`: `data/`, `.venv/`, `build_out/`, `*.pdf`, `*.log`, `fix_report.txt`, `__pycache__/`.
- `requirements.txt` pinned from the working venv, minus unused packages.
- `setup.bat`: create venv, install, run `setup_word_addin.ps1` (optional step), start.
- Defaults cleaned: `field_hint` becomes empty and editable; no `D:\JOURNALS`, no user name,
  no thesis topic in code or docs.
- README rewritten for a stranger: what it does, what goes to Google (question + passages +
  paper text for embedding), setup, limits. The old "nothing leaves the laptop" promise is removed.
- LICENSE: user to choose (MIT suggested).
- Names: the app never uses the names, logos or wording of Zotero or Mendeley, except
  "import a BibTeX/RIS export from Zotero or Mendeley".

## The parts that bite

- **Free-tier limits.** Indexing embeds every chunk. A 20-page paper is about 150 chunks.
  Show progress, back off on 429, resume after restart (the queue already does).
- **Privacy change.** Paper text now goes to Google for embedding. Say so before the first index.
- **Prompt injection.** PDF text reaches the model. Answers are rendered as plain text, and
  citations are checked in code. Keep both.
- **Two apps, one port.** The old exe and the new copy both use 8765. Tests use another port.
- **Local HTTPS certificate** for the Word add-in is generated per machine into `data/certs`; never commit it.
- **Word add-in on a stranger's PC** needs the trust step; document it, do not automate past the Windows prompt.

## Build order

1. Copy code into the repo, `.gitignore`, test data folder, app starts with no key. (S02 loads)
2. `ai.py` + `meta` table + key setting. Index 3 test PDFs. (F02)
3. `ask.py` + `/api/ask` + tests. (F03 backend)
4. Ask tab. (S05)
5. Upload route. (F02)
6. Recalibrate scores; Find references works on Gemini. (S04)
7. Setup script, README, licence, personal-data scan. (F01)
8. Full test pass in the browser; rebuild exe only when asked.

Later slices: 2 open-access download, 3 browser save button, 4 CSL styles + Ask in Word.
