"""Read a folder of PDFs into page-tagged text chunks."""
import logging
import re
from pathlib import Path

from pypdf import PdfReader

logging.getLogger("pypdf").setLevel(logging.ERROR)  # malformed PDFs warn a lot; skipped files are reported instead

CHUNK_CHARS = 900
OVERLAP = 150


def chunk_text(text, size=CHUNK_CHARS, overlap=OVERLAP):
    """Split one page of text into overlapping pieces."""
    text = re.sub(r"\s+", " ", text).strip()
    if not text:
        return []
    step = size - overlap
    return [text[i:i + size] for i in range(0, max(len(text) - overlap, 1), step)]


def load_folder(folder):
    """Return (chunks, skipped). Each chunk is {paper, page, text}; page is 1-based."""
    folder = Path(folder)
    if not folder.is_dir():
        raise FileNotFoundError(f"Not a folder: {folder}")
    chunks, skipped = [], []
    for pdf in sorted(folder.rglob("*.pdf")):
        name = pdf.relative_to(folder).as_posix()  # path, not file name: different papers share names in subfolders
        try:
            pages = PdfReader(pdf).pages
            found = bad = 0
            for number, page in enumerate(pages, start=1):
                try:
                    text = page.extract_text() or ""
                except Exception:  # one unreadable page must not drop the rest of the paper
                    bad += 1
                    continue
                for piece in chunk_text(text):
                    chunks.append({"paper": name, "page": number, "text": piece})
                    found += 1
            if not found:
                skipped.append((name, "no text (scanned?)"))
            elif bad:
                skipped.append((name, f"indexed, but {bad} unreadable pages were left out"))
        except Exception as error:  # one broken PDF must not stop the whole build
            skipped.append((name, str(error)[:120]))
    return chunks, skipped
