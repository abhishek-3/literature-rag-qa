import tempfile
import unittest
from pathlib import Path
from unittest import mock

import streamlit as st
from streamlit.testing.v1 import AppTest

from rag import answer

APP = str(Path(__file__).resolve().parent.parent / "app.py")
SOURCE = {"paper": "a.pdf", "page": 2, "text": "<script>x</script>", "score": 0.9}
RESULT = {"answer": "Fast [a.pdf, p. 2]", "cited": [SOURCE], "sources": [SOURCE]}


class AppTest_(unittest.TestCase):
    def setUp(self):
        st.cache_data.clear()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        (Path(tmp.name) / "chunks.json").write_text("[]")
        self.ask = mock.Mock(return_value=RESULT)
        for patcher in (
            mock.patch.object(answer.index, "DATA_DIR", Path(tmp.name)),
            mock.patch.object(answer, "_store", return_value=(None, [SOURCE])),
            mock.patch.object(answer, "answer", self.ask),
        ):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_same_question_and_settings_call_the_model_once(self):
        at = AppTest.from_file(APP, default_timeout=30).run()
        at.text_input[0].set_value("how does humidity matter?").run()
        at.run()  # Streamlit reruns the script on any widget change
        self.assertFalse(at.exception)
        self.assertEqual(self.ask.call_count, 1)

    def test_different_passage_count_asks_again(self):
        at = AppTest.from_file(APP, default_timeout=30).run()
        at.text_input[0].set_value("how does humidity matter?").run()
        at.slider[0].set_value(7).run()
        self.assertEqual(self.ask.call_count, 2)

    def test_answer_is_not_rendered_as_markdown(self):
        evil = "![x](http://attacker.example/?q=1)\n\nsecond paragraph [a.pdf, p. 2]"
        self.ask.return_value = {**RESULT, "answer": evil}
        at = AppTest.from_file(APP, default_timeout=30).run()
        at.text_input[0].set_value("anything").run()
        shown = next(m.value for m in at.markdown if "attacker" in m.value)
        self.assertTrue(shown.startswith("<div>") and "\n" not in shown)  # one HTML block: never parsed as Markdown
        self.assertIn("second paragraph", shown)

    def test_passage_text_is_html_escaped(self):
        at = AppTest.from_file(APP, default_timeout=30).run()
        at.text_input[0].set_value("anything").run()
        shown = at.markdown[-1].value
        self.assertIn("&lt;script&gt;", shown)
        self.assertNotIn("<script>", shown)


if __name__ == "__main__":
    unittest.main()
