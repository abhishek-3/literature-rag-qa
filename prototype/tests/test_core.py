import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from pypdf import PdfWriter

from rag import index, ingest

WORDS = ["ammonia", "humidity", "catalyst", "selectivity", "recovery", "ethanol"]


def fake_embed(texts):
    """Bag of known words, normalised: offline stand-in for the real model."""
    vectors = np.array([[t.lower().count(w) for w in WORDS] for t in texts], dtype="float32") + 1e-3
    return vectors / np.linalg.norm(vectors, axis=1, keepdims=True)


class ChunkTest(unittest.TestCase):
    def test_empty_page_gives_no_chunks(self):
        self.assertEqual(ingest.chunk_text("  \n "), [])

    def test_short_page_is_one_chunk(self):
        self.assertEqual(ingest.chunk_text("a  b\nc"), ["a b c"])

    def test_long_page_overlaps_and_covers_end(self):
        text = "".join(str(i % 10) for i in range(2000))
        pieces = ingest.chunk_text(text, size=900, overlap=150)
        self.assertTrue(all(len(p) <= 900 for p in pieces))
        self.assertEqual(pieces[0][-150:], pieces[1][:150])
        self.assertTrue(text.endswith(pieces[-1]))


class LoadFolderTest(unittest.TestCase):
    def test_missing_folder_raises(self):
        with self.assertRaises(FileNotFoundError):
            ingest.load_folder("no/such/folder")

    def test_blank_and_broken_pdfs_are_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            writer = PdfWriter()
            writer.add_blank_page(width=200, height=200)
            writer.write(Path(tmp) / "blank.pdf")
            (Path(tmp) / "broken.pdf").write_bytes(b"not a pdf")
            chunks, skipped = ingest.load_folder(tmp)
        self.assertEqual(chunks, [])
        self.assertEqual(sorted(name for name, _ in skipped), ["blank.pdf", "broken.pdf"])


    def test_same_file_name_in_two_folders_gets_two_paper_names(self):
        with tempfile.TemporaryDirectory() as tmp:
            for folder in ("", "intro"):
                (Path(tmp) / folder).mkdir(exist_ok=True)
                writer = PdfWriter()
                writer.add_blank_page(width=200, height=200)
                writer.write(Path(tmp) / folder / "ref1.pdf")
            _, skipped = ingest.load_folder(tmp)
        self.assertEqual(sorted(name for name, _ in skipped), ["intro/ref1.pdf", "ref1.pdf"])


    def test_unreadable_page_does_not_drop_the_paper(self):
        class Page:
            def __init__(self, text):
                self.text = text

            def extract_text(self):
                if self.text is None:
                    raise ValueError("Reached maximum number of tokens per stream.")
                return self.text

        class Reader:
            def __init__(self, path):
                self.pages = [Page("page one text"), Page(None), Page("page three text")]

        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "big.pdf").write_bytes(b"x")
            with mock.patch.object(ingest, "PdfReader", Reader):
                chunks, skipped = ingest.load_folder(tmp)
        self.assertEqual([c["page"] for c in chunks], [1, 3])
        self.assertEqual(skipped, [("big.pdf", "indexed, but 1 unreadable pages were left out")])


class IndexTest(unittest.TestCase):
    chunks = [
        {"paper": "a.pdf", "page": 1, "text": "The catalyst converts ammonia at room temperature"},
        {"paper": "b.pdf", "page": 3, "text": "humidity lowers the recovery of the sensor"},
        {"paper": "c.pdf", "page": 7, "text": "ethanol selectivity of doped films"},
    ]

    def test_search_returns_best_match_first(self):
        built = index.build(self.chunks, embed_fn=fake_embed)
        hits = index.search(built, self.chunks, "effect of humidity on recovery", k=2, embed_fn=fake_embed)
        self.assertEqual((hits[0]["paper"], hits[0]["page"]), ("b.pdf", 3))
        self.assertEqual(len(hits), 2)

    def test_k_larger_than_index_is_capped(self):
        built = index.build(self.chunks, embed_fn=fake_embed)
        self.assertEqual(len(index.search(built, self.chunks, "ammonia", k=50, embed_fn=fake_embed)), 3)

    def test_save_and_load_round_trip(self):
        built = index.build(self.chunks, embed_fn=fake_embed)
        with tempfile.TemporaryDirectory() as tmp:
            index.save(built, self.chunks, tmp)
            loaded, chunks = index.load(tmp)
        self.assertEqual(chunks, self.chunks)
        self.assertEqual(loaded.ntotal, 3)

    def test_load_rejects_mismatched_files(self):
        built = index.build(self.chunks, embed_fn=fake_embed)
        with tempfile.TemporaryDirectory() as tmp:
            index.save(built, self.chunks[:2], tmp)  # as if chunks.json came from an older build
            with self.assertRaisesRegex(RuntimeError, "do not match"):
                index.load(tmp)

    def test_save_leaves_no_temp_files(self):
        built = index.build(self.chunks, embed_fn=fake_embed)
        with tempfile.TemporaryDirectory() as tmp:
            index.save(built, self.chunks, tmp)
            self.assertEqual(sorted(p.name for p in Path(tmp).iterdir()), ["chunks.json", "index.faiss"])

    def test_load_without_index_explains_fix(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(FileNotFoundError, "build_index"):
            index.load(tmp)


if __name__ == "__main__":
    unittest.main()
