# Recon map: reference manager (Zotero + Mendeley) vs Reference Tracker

Clean room. We match what these tools let a user do. We copy no code, text, icons, names
or layouts from them. Zotero is AGPL: reading its source would bind this project, so we do not.

## Scope

- App: desktop reference manager for Windows + Word add-in.
- Slice: add PDFs -> automatic details -> organise -> read and highlight -> cite in Word,
  plus our own addition: ask a question, get an answer cited to paper and page.
- For: researchers who install it from the public repo and use their own papers and their own Gemini key.

## Sources

Feature lists below come from general knowledge of the public help pages. They were NOT
re-read in this session and no account was used. Re-read before claiming parity publicly.

| source | URL |
|---|---|
| Zotero documentation | https://www.zotero.org/support/ |
| Zotero Word plugin | https://www.zotero.org/support/word_processor_integration |
| Mendeley Reference Manager | https://www.mendeley.com/reference-management/reference-manager |
| Mendeley Cite (Word) | https://www.mendeley.com/reference-management/mendeley-cite |

Note: "Mendeley Desktop" is retired; Mendeley Reference Manager + Mendeley Cite replaced it.
No reference screenshots were taken (`replica/screens/` is empty), so visual diff is not possible yet.

## Screens (ours)

| ID | screen | where | state today |
|---|---|---|---|
| S01 | Home dashboard | `web/index.html#tab-home` | built |
| S02 | Library (list, collections, tags, details) | `#tab-library` | built |
| S03 | PDF reader with highlights | `web/reader.html` | built |
| S04 | Find references for a sentence | `#tab-check` | built |
| S05 | Ask (question -> cited answer) | `#tab-ask` | NEW, slice 1 |
| S06 | Highlights and notes | `#tab-notes` | built |
| S07 | PDF requests | `#tab-requests` | built |
| S08 | Settings | `#tab-settings` | built; needs Gemini key field |
| S09 | Word panel | `addin/taskpane.html` | built |
| S10 | First run: paste Gemini key, add papers | welcome guide in `web/ux.js` | change, slice 1 |

## Flows

```
F01 Install            clone repo -> setup.bat -> start -> paste Gemini key           (slice 1)
F02 Add papers         S02 Add folder / drop PDFs -> indexed -> details filled        (built; upload route slice 1)
F03 Ask                S05 type question -> answer -> click citation -> S03 at page   (slice 1)
F04 Cite in Word       S09 select sentence -> find -> Cite here -> bibliography       (built)
F05 Paper not in library  S04/S05 search online -> add -> open-access PDF fetched or request  (slice 2)
F06 Move from Zotero/Mendeley  export BibTeX/RIS there -> import here                 (built)
```

## Data model (existing, `server/db.py`)

documents, chunks (page, text, emb 768-float), chunks_fts, annotations, collections,
doc_collections, tags, doc_tags, requests. Confidence: high (read from code).
Missing: a record of which embedding model made the vectors (needed for the Gemini switch).

## Cannot or will not clone

Cloud sync, group libraries, mobile apps, Mendeley's recommendations and network,
Zotero's 10,000-style CSL repository as-is (it can be used later under its own licence).

## Size

Slice 1 (Ask + Gemini + public install): M, a few days.
Slice 2 (open-access download): S. Slice 3 (browser button): M. Slice 4 (CSL, Ask in Word): M.
Sync and groups: XL, rescope.

Hard parts: Gemini free-tier limits while indexing; recalibrating similarity scores for a new
embedding model; publishing without any personal data.
