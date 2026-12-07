"""Build the search index from a folder of PDFs.

Usage: python build_index.py <pdf folder>
"""
import sys

from rag import index, ingest


def main(argv):
    if len(argv) != 2:
        sys.exit(__doc__)
    chunks, skipped = ingest.load_folder(argv[1])
    if not chunks:
        sys.exit("No text found in any PDF. Nothing indexed.")
    papers = len({c["paper"] for c in chunks})
    print(f"Read {papers} papers, {len(chunks)} chunks. Embedding...")
    index.save(index.build(chunks), chunks)
    print(f"Index saved to {index.DATA_DIR}")
    for name, reason in skipped:
        print(f"  skipped {name}: {reason}")


if __name__ == "__main__":
    main(sys.argv)
