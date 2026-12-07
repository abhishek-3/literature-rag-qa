# Reference Tracker

A desktop reference manager for Windows with a built-in question-answering tool and a Word panel.

- **Library:** add PDFs (upload or watch a folder), edit details, organise in collections, read and highlight in the built-in viewer.
- **Ask:** type a question and get an answer written only from your own papers. Every sentence cites the paper and page, and each source card opens the PDF at that page. If your papers do not cover the question, it says so instead of guessing.
- **Find references:** paste a sentence and see which of your papers support it, plus matches from OpenAlex, Semantic Scholar and arXiv.
- **Word panel:** select a sentence in Word, find a reference, insert a citation and a bibliography in many styles.
- Import and export BibTeX and RIS.

## Install

1. Install Python 3.12 or newer from python.org (tick "Add python.exe to PATH").
2. Double-click `setup.bat`.
3. Get a free Gemini API key at https://aistudio.google.com/apikey.
4. Double-click `start.bat`, open **Settings** and paste the key.
5. Optional, for Word: double-click `SETUP (double-click me).bat`. It trusts a certificate for `localhost` only and registers the panel. Run `setup_word_addin.ps1 -Uninstall` to undo it.

## What is sent to Google

The app uses the Gemini API for embeddings and answers. Gemini receives:

- the text of every PDF you add, in chunks, to index it;
- each question you ask, with the passages found for it;
- each sentence you check in the Find references tab or the Word panel.

Look-ups by DOI or arXiv id go to Crossref, OpenAlex, Semantic Scholar and arXiv; online search sends only keywords you approve. Your library, notes and settings stay in `data\` on your computer. Do not add papers you are not allowed to send to a third party. Free-tier Gemini data may be used by Google to improve its products, so check Google's current terms.

## Limits

- Windows only (desktop window, Word panel and shortcuts use Windows features).
- The free Gemini tier allows about 100 embedding requests per minute and 1,000 per day. A big library indexes slowly and may take several days on the free tier; indexing resumes where it stopped.
- Answers come from a language model. Read the cited passage before you rely on it.
- The percentage shown by Find references is a rough guide, not a probability.
- Not affiliated with Zotero, Mendeley or Microsoft.

## Development

```
.venv\Scripts\python -m unittest discover -s tests
```

Tests use fake Gemini replies and need no key. Set `RT_DATA` to a scratch folder so tests and experiments never touch your library. `prototype/` holds an earlier Streamlit + FAISS version of the question-answering idea.

Licence: MIT.
