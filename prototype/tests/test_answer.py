import unittest
from unittest import mock

from rag import answer

SOURCES = [
    {"paper": "a.pdf", "page": 2, "text": "x", "score": 0.9},
    {"paper": "b.pdf", "page": 5, "text": "y", "score": 0.8},
]


class CiteTest(unittest.TestCase):
    def test_markers_become_paper_and_page(self):
        text, used = answer.cite("Fast response [S1]. Low limit [S1, S2].", SOURCES)
        self.assertEqual(text, "Fast response [a.pdf, p. 2]. Low limit [a.pdf, p. 2; b.pdf, p. 5].")
        self.assertEqual(used, SOURCES)

    def test_invented_numbers_are_dropped(self):
        text, used = answer.cite("Claim [S7]. Other [S2, S9].", SOURCES)
        self.assertEqual(text, "Claim. Other [b.pdf, p. 5].")
        self.assertEqual(used, [SOURCES[1]])

    def test_paper_reference_numbers_are_not_citations(self):
        text, used = answer.cite("As shown in [2] by others [S1].", SOURCES)
        self.assertEqual(text, "As shown in [2] by others [a.pdf, p. 2].")
        self.assertEqual(used, [SOURCES[0]])


class AnswerTest(unittest.TestCase):
    def setUp(self):
        patcher = mock.patch.object(answer, "retrieve", return_value=SOURCES)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_answer_cites_retrieved_passages(self):
        result = answer.answer("why?", generate=lambda p: "Because [S2].")
        self.assertEqual(result["answer"], "Because [b.pdf, p. 5].")
        self.assertEqual(result["cited"], [SOURCES[1]])

    def test_prompt_contains_passages_and_question(self):
        seen = []
        answer.answer("what limit?", generate=lambda p: seen.append(p) or "ok [S1]")
        self.assertIn("[S2] (b.pdf, page 5)", seen[0])
        self.assertIn("Question: what limit?", seen[0])

    def test_not_found_has_no_citations(self):
        result = answer.answer("off topic", generate=lambda p: answer.NOT_FOUND)
        self.assertEqual((result["answer"], result["cited"]), (answer.NOT_FOUND, []))

    def test_answer_without_valid_citation_is_refused(self):
        for raw in ("Plain claim.", "Claim [S9]."):
            result = answer.answer("q", generate=lambda p: raw)
            self.assertEqual((result["answer"], result["cited"]), (answer.NOT_FOUND, []), raw)

    def test_answer_mentioning_refusal_later_is_kept(self):
        raw = "Response drops with humidity [S1]. " + answer.NOT_FOUND
        self.assertTrue(answer.answer("q", generate=lambda p: raw)["cited"])

    def test_empty_question_rejected(self):
        with self.assertRaises(ValueError):
            answer.answer("   ")


class StoreTest(unittest.TestCase):
    def test_reloads_when_index_files_change(self):
        import os
        import tempfile
        from pathlib import Path
        answer._load.cache_clear()
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(answer.index, "DATA_DIR", Path(tmp)), \
                mock.patch.object(answer.index, "load", side_effect=["old", "new"]) as load:
            (Path(tmp) / "chunks.json").write_text("[]")
            self.assertEqual(answer._store(), "old")
            self.assertEqual(answer._store(), "old")  # unchanged files: cached
            (Path(tmp) / "chunks.json").write_text("[1]")
            os.utime(Path(tmp) / "chunks.json", ns=(1, 1))  # timestamps can tie within one clock tick
            self.assertEqual(answer._store(), "new")
            self.assertEqual(load.call_count, 2)
        answer._load.cache_clear()


if __name__ == "__main__":
    unittest.main()
