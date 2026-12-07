# Literature RAG Q&A

Ask questions about a folder of research papers (built for MXene gas sensing).
Every answer cites the source paper and page. Python, FAISS, Gemini, Streamlit.

## Setup

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
$env:GEMINI_API_KEY = "your key"
```

## Use

```powershell
.\.venv\Scripts\python build_index.py "path\to\pdf\folder"   # once, or when papers change
.\.venv\Scripts\python -m streamlit run app.py
```

PDFs are never copied or committed; `data/` (the index) is git-ignored because it
holds paper text.

## How it works

PDF pages -> ~900-character chunks tagged `(paper, page)` -> local embeddings
(`all-MiniLM-L6-v2`) -> FAISS exact search -> top passages go to Gemini, which must
answer only from them and cite `[n]`. Code maps each `[n]` back to paper and page and
drops any number that was not retrieved. If the passages do not answer, it says so.

## Evaluate retrieval

Write your own questions in `eval/questions.json` (answers known from your literature
review), then:

```powershell
.\.venv\Scripts\python evaluate.py
```

```json
[{"question": "...", "paper": "file-name.pdf", "page": 4}]
```

`paper` is the PDF's path relative to the indexed folder, with `/` (for example `ref1.pdf` or
`intro/ref1.pdf`), exactly as shown in citations. A question is a hit if the expected paper (and page, when given) is in the top 3
passages. `page` is optional. The file ships with one sample question: replace it.

## Tests

```powershell
.\.venv\Scripts\python -m unittest discover -s tests
```

Tests run offline.

## Limits

- Scanned PDFs without text are skipped, and unreadable pages are left out. Both are listed
  when indexing; check that list, since a skipped paper cannot be cited.
- Model name is the `LLM_MODEL` constant in `rag/answer.py`; Google retires names,
  so update it if you get a 404.
