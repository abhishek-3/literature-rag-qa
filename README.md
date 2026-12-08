# Reference Tracker

A desktop reference manager for Windows with a built-in question-answering tool and a Word panel.

- **Library:** add PDFs (upload or watch a folder), edit details, organise in collections, read and highlight in the built-in viewer.
- **Ask this paper:** while reading, ask about the open paper from the side panel, or pick a ready-made question (what it is about and its conclusions, methods, key numbers, limitations, comparison with earlier work). Answers cite the page, and a button jumps to the passage and highlights it.
- **Ask:** type a question and get an answer written only from your own papers. Every sentence cites the paper and page, and each source card opens the PDF at that page. If your papers do not cover the question, it says so instead of guessing.
- **Find references:** paste a sentence and see which of your papers support it, plus matches from OpenAlex, Semantic Scholar and arXiv.
- **Word panel:** select a sentence in Word, find a reference, insert a citation and a bibliography in many styles.
- Import and export BibTeX and RIS.

## Install

1. Install Python 3.12 or newer from python.org (tick "Add python.exe to PATH").
2. Double-click `setup.bat`.
3. Get a free Gemini API key at https://aistudio.google.com/apikey.
4. Double-click `start.bat`, open **Settings** and paste the key.
5. Optional, recommended: install [Ollama](https://ollama.com) and run `ollama pull qwen3:4b-instruct-2507-q4_K_M`. The app then answers with this local model when Gemini's free limit runs out (see below).
6. Optional, for Word: double-click `SETUP (double-click me).bat`. It trusts a certificate for `localhost` only and registers the panel. Run `setup_word_addin.ps1 -Uninstall` to undo it.

## What is sent to Google

The app uses the Gemini API for embeddings and answers. Gemini receives:

- the text of every PDF you add, in chunks, to index it;
- each question you ask, with the passages found for it;
- each sentence you check in the Find references tab or the Word panel.

Look-ups by DOI or arXiv id go to Crossref, OpenAlex, Semantic Scholar and arXiv; online search sends only keywords you approve. Your library, notes and settings stay in `data\` on your computer. `data\vectors.npz` is a copy of the search index, so search is ready a few seconds sooner after start; it is rebuilt by itself and can be deleted at any time. Do not add papers you are not allowed to send to a third party. Free-tier Gemini data may be used by Google to improve its products, so check Google's current terms.

## When Gemini runs out: local model (Ollama)

The free Gemini tier allows a limited number of requests a day. When Gemini refuses because that limit is used up, or keeps failing after retries, the app switches on its own to a model running on your computer through Ollama, if Ollama is running and has the model installed:

- **Answers and verdicts** (Ask, "needs a citation?", support verdicts) come from the local model. The Ask tab says when this happened. The answer is written on your computer.
- **Search:** your library was indexed with Gemini embeddings, and vectors from two models cannot be mixed. So when the embedding limit is used up, Ask and Find references both find passages by keyword search instead. Find then shows a "word match" score rather than a similarity score, and it can miss passages that say the same thing in other words. Citing, the bibliography and citation updates never need Gemini.
- **Indexing** new PDFs pauses and resumes on its own once the limit resets. Ollama is not used for indexing.

Turn this off, or pick another model, in **Settings** ("Local model when Gemini runs out", "Ollama model").

### Everything on your computer

To use no Google service at all, set **Settings > "AI runs on"** to "This computer only (Ollama)". Then indexing, search and answers all run through Ollama, and no text or key is sent to Google. Install the search model first with `ollama pull nomic-embed-text`. A library indexed with Gemini must be re-indexed after the switch (and again if you switch back), because vectors from two models cannot be mixed; the app asks for this. On the laptop below, local answers take about 5 to 25 seconds (Gemini: 2 to 5). The search model runs on the processor, so the graphics card keeps all its memory for the answer model: with both on a 4 GB card, answers were 8 times slower. The cost is slower indexing, about 1.5 minutes for a typical paper.

The app loads the whole model onto the graphics card when it can (Ollama's default leaves part of it on the CPU, which was about 3 times slower in our tests), keeps it loaded for 30 minutes, starts loading it as soon as Gemini runs out, and shows the answer while it is being written.

Measured on a laptop with an Intel Core i7-1360P, Intel Arc A370M graphics (4 GB) and 32 GB RAM, answering from 6 passages (about 900 tokens of input):

| Setup | First words appear | Full answer |
|---|---|---|
| Gemini (online) | 2–5 s | 2–5 s |
| `qwen3:4b-instruct-2507-q4_K_M`, model already loaded | 2–5 s | 6–13 s |
| same, first question (model loading) | about 12 s | about 16 s |
| same model on the CPU only, for comparison | 4–27 s | 6–48 s |

On our test library the local model answered the questions it could find passages for, with page citations, and refused an off-topic one. Small local models still miss more often than Gemini, and keyword search finds fewer passages than meaning-based search. We tried `qwen3:1.7b` too: it is faster but cited a passage for a fact the passage did not contain, so it is not recommended. A computer without a usable GPU will be closer to the CPU-only row.

## Limits

- Windows only (desktop window, Word panel and shortcuts use Windows features).
- The free Gemini tier allows about 100 embedding requests per minute and 1,000 per day. A big library indexes slowly and may take several days on the free tier; indexing resumes where it stopped. The local fallback covers answers, not indexing.
- Answers come from a language model. Read the cited passage before you rely on it.
- The percentage shown by Find references is a rough guide, not a probability.
- Not affiliated with Zotero, Mendeley or Microsoft.

## Development

```
.venv\Scripts\python -m unittest discover -s tests
```

Tests use fake Gemini replies and need no key. Set `RT_DATA` to a scratch folder so tests and experiments never touch your library. `prototype/` holds an earlier Streamlit + FAISS version of the question-answering idea.

Licence: MIT.
