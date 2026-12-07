# Plan: Reference Tracker + Q&A, public

Read `replica/architecture.md` first. Feature status: `replica/features.csv`.

Rule for every step: never edit the original reference tracker folder (the live app and library).
Work in this repo with `RT_DATA` set to a test folder and a port other than 8765.
No personal paths, names, keys or PDFs in any committed file.

| # | Step | Model | Done when |
|---|---|---|---|
| 1 | Copy `server/`, `web/`, `addin/`, scripts into this repo; move the Streamlit prototype to `prototype/`; `.gitignore`; app starts on test data with no key | Sonnet | Library tab loads; prototype tests still pass |
| 2 | `server/ai.py` (Gemini embed + chat, retry), delete Ollama, `meta` table, key setting that is never returned or logged | Opus | 3 test PDFs index; unit tests with a fake client pass; no-key gives 409 |
| 3 | `server/ask.py` + `POST /api/ask`, shared retrieval with `local_search`, citation checks ported with tests | Opus | A real question returns an answer whose citations are all in the retrieved chunks |
| 4 | Ask tab (design tokens from `web/style.css`, plain-text answer, source cards open the reader at the page) | Sonnet | Asked in the browser, no console errors, keyboard only works |
| 5 | `POST /api/upload` with PDF check, size cap, safe file name | Opus | Dropped PDF is indexed; non-PDF and path tricks are rejected by tests |
| 6 | Recalibrate similarity anchors for Gemini embeddings | Opus | Find references shows sensible % on known pairs |
| 6b | Security hardening of inherited code (found by review, confirmed by reading): `server/bibapi.py:139` writes to a client-supplied path (any web page the user visits could call the local API; no Origin check exists anywhere in `server/`). Fix: drop `path` from export (browser download or native save dialog), reject requests whose Origin is not the app or the add-in, per-launch token header. `server/styles.py` lines 101-237: `_initials(...)` and `year` are not HTML-escaped in the bibliography. Fix: `e()` on every interpolated value, validate `year` as int on edit and import. The Origin check also covers `/api/settings` and `/api/add-path` (reject UNC paths there); require `Content-Type: application/json`. `web/app.js` settings form interpolates `min_score` and `online_sources` keys unescaped: `esc()` them, and validate types in `update_settings` (int score, known bool sources, style in `styles.STYLES`). Add tests for each | Opus | Tests fail on the old code and pass on the new; cross-site POST to `/api/export` is rejected |
| 7 | `setup.bat`, `requirements.txt`, README, licence, scan for personal data | Sonnet | Fresh clone in a new folder installs and starts |
| 8 | Test pass (`/replica-test`), feature diff (`/replica-diff`), then publish steps (`/replica-deploy`, `/replica-launch`) | Sonnet | Report written; push only after the user says so |
| - | A bug Opus could not fix | Fable | - |

## Open decisions (user)

1. Licence (MIT suggested).
2. The outer `Code` git repo already holds two commits of this folder. This folder must become
   its own repo before pushing to `its own GitHub repository`.
3. Your own 1,088-paper library must be re-indexed with Gemini (about 237,000 chunks) if you
   move to the new app. The free tier may take days. Until then keep using the current app.
4. Resume wording: the app uses NumPy search and a web UI; FAISS and Streamlit live only in `prototype/`.
