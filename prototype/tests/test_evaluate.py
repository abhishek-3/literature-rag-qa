import unittest

from evaluate import is_hit

HITS = [{"paper": "a.pdf", "page": 2}, {"paper": "b.pdf", "page": 5}]


class IsHitTest(unittest.TestCase):
    def test_paper_and_page_match(self):
        self.assertTrue(is_hit({"paper": "b.pdf", "page": 5}, HITS))

    def test_right_paper_wrong_page_misses(self):
        self.assertFalse(is_hit({"paper": "b.pdf", "page": 9}, HITS))

    def test_no_page_means_paper_only(self):
        self.assertTrue(is_hit({"paper": "a.pdf"}, HITS))

    def test_absent_paper_misses(self):
        self.assertFalse(is_hit({"paper": "z.pdf"}, HITS))


if __name__ == "__main__":
    unittest.main()
