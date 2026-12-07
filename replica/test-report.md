# Test report, slice 1

Date: 2026-12-07. Data: scratch folders only, never the user's library.

## Automated
- 39 tests in `tests/test_server.py`, all pass in the project venv and in a fresh venv built from `requirements.txt`.
- Covers: Ask (markers, refusal retry, empty question), upload (name safety, non-PDF, size cap, duplicate), security (foreign Origin and Host, UNC paths, HTML escaping, settings validation, export writes nothing), retry hint.

## Smoke run (plain HTTP on a scratch port)
- Library page and Word panel: 200.
- Settings response holds no key text, only `gemini_key_set`.
- Ask on an empty library: "Your library does not answer this question."
- Upload of non-PDF bytes: 400. POST with a foreign Origin: 403.

## Done earlier in a browser
- Ask tab: asked, source card opened the reader at the page, no console errors.
- Upload via file picker indexed a real paper.

## Not verified
- `start.bat` and `setup.bat` from a fresh clone (install and tests verified, launch not).
- Word panel in real Word.
- Similarity percentages: scale still from the old embedding model (Gemini daily quota ran out before recalibration).
- Large library indexing time on the free tier.
