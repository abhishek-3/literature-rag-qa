"""Server tests. Offline: Gemini is replaced by fakes. Run from the repo root:
.venv\\Scripts\\python -m unittest discover -s tests
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

# The server reads RT_DATA at import time: point it at a throwaway folder before importing anything.
_TMP = tempfile.mkdtemp(prefix="rt_test_")
os.environ["RT_DATA"] = _TMP
os.environ.pop("GEMINI_API_KEY", None)
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "server"))

import ai  # noqa: E402
import db  # noqa: E402
import index  # noqa: E402
from config import SETTINGS  # noqa: E402
from google.genai import errors  # noqa: E402

KEY = "test-key-SHOULD-NEVER-APPEAR-1234"
BASE = f"http://localhost:{SETTINGS['port']}"  # the app refuses any other Host


def api_error(code):
    return errors.APIError(code, {"error": {"code": code, "message": f"fake {code}", "status": "X"}})


class FakeModels:
    def __init__(self):
        self.embed_calls = []

    def embed_content(self, model, contents, config):
        self.embed_calls.append(list(contents))
        rows = [mock.Mock(values=[float(len(t)), 1.0] + [0.0] * (ai.DIM - 2)) for t in contents]
        return mock.Mock(embeddings=rows)

    def generate_content(self, model, contents, config):
        return mock.Mock(text='{"ok": true}')


class RetryTest(unittest.TestCase):
    def test_rate_limit_is_retried_then_succeeds(self):
        calls, waits = [], []

        def call():
            calls.append(1)
            if len(calls) < 3:
                raise api_error(429)
            return "done"

        self.assertEqual(ai._with_retry(call, sleep=waits.append), "done")
        self.assertEqual(waits, list(ai.RETRY_WAITS[:2]))

    def test_rate_limit_waits_as_long_as_gemini_asks(self):
        waits, calls = [], []
        err = errors.APIError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                                              "message": "Quota exceeded. Please retry in 12.5s."}})

        def call():
            calls.append(1)
            if len(calls) < 2:
                raise err
            return "done"

        ai._with_retry(call, sleep=waits.append)
        self.assertEqual(waits, [13.5])

    def test_gives_up_after_all_waits(self):
        def call():
            raise api_error(503)

        with self.assertRaisesRegex(RuntimeError, "503"):
            ai._with_retry(call, sleep=lambda s: None)

    def test_daily_limit_fails_at_once(self):
        waits = []
        err = errors.APIError(429, {"error": {"code": 429, "status": "RESOURCE_EXHAUSTED",
                                              "message": "Quota exceeded: embed_content_free_tier_requests per day"}})
        with self.assertRaises(ai.DailyLimit):
            ai._with_retry(lambda: (_ for _ in ()).throw(err), sleep=waits.append)
        self.assertEqual(waits, [])

    def test_bad_request_is_not_retried(self):
        waits = []
        with self.assertRaisesRegex(RuntimeError, "400"):
            ai._with_retry(lambda: (_ for _ in ()).throw(api_error(400)), sleep=waits.append)
        self.assertEqual(waits, [])


class EmbedTest(unittest.TestCase):
    def setUp(self):
        self.models = FakeModels()
        patcher = mock.patch.object(ai, "_client", return_value=mock.Mock(models=self.models))
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_batches_and_normalises(self):
        v = ai.embed(["a" * n for n in range(1, 251)])
        self.assertEqual(v.shape, (250, ai.DIM))
        self.assertEqual([len(b) for b in self.models.embed_calls], [100, 100, 50])
        np.testing.assert_allclose(np.linalg.norm(v, axis=1), 1.0, rtol=1e-5)

    def test_fewer_vectors_than_texts_is_an_error(self):
        self.models.embed_content = lambda model, contents, config: mock.Mock(
            embeddings=[mock.Mock(values=[1.0] * ai.DIM)])  # what gemini-embedding-2 does with a list
        with self.assertRaisesRegex(RuntimeError, "1 vectors for 3 texts"):
            ai.embed(["a", "b", "c"])

    def test_empty_input_makes_no_call(self):
        self.assertEqual(ai.embed([]).shape, (0, ai.DIM))
        self.assertEqual(self.models.embed_calls, [])

    def test_empty_string_is_padded(self):
        ai.embed([""])
        self.assertEqual(self.models.embed_calls, [[" "]])


class NoKeyTest(unittest.TestCase):
    def test_no_key_raises_nokey(self):
        with mock.patch.dict(SETTINGS, {"gemini_api_key": ""}):
            with self.assertRaises(ai.NoKey):
                ai.embed(["x"])


class ModelTagTest(unittest.TestCase):
    def setUp(self):
        db.x("DELETE FROM chunks")
        db.x("INSERT INTO chunks_fts(chunks_fts) VALUES('delete-all')")
        db.x("DELETE FROM documents")
        db.x("DELETE FROM meta")
        index.REINDEX_NEEDED.clear()
        self.addCleanup(index.REINDEX_NEEDED.clear)
        index.VECTOR_CACHE.unlink(missing_ok=True)

    def test_vector_cache_is_used_until_the_library_changes(self):
        did = db.x("INSERT INTO documents(key, path, sha1, title, status, has_pdf) VALUES ('k6','c.pdf','s6','t','ready',1)")
        vecs = np.random.default_rng(1).random((3, ai.DIM)).astype(np.float32)
        ids = db.insert_chunks(did, [(1, f"text {i}", v.tobytes()) for i, v in enumerate(vecs)])
        idx = index.INDEX
        self.assertEqual(idx.load(), "db")
        self.assertTrue(index.VECTOR_CACHE.exists())
        self.assertEqual(idx.load(), "cache")
        self.assertEqual(idx.ids.tolist(), ids)
        np.testing.assert_allclose(idx.mat, vecs, atol=1e-3)  # stored in half precision
        idx.remove_doc(did)  # a paper changed: the cache must not be trusted, even if ids come back the same
        self.assertFalse(index.VECTOR_CACHE.exists())
        self.assertEqual(idx.load(), "db")
        db.set_meta("embed_model", "another-model:768")  # re-indexed with another model, same passage ids
        self.assertEqual(idx.load(), "db")
        index.VECTOR_CACHE.write_bytes(b"damaged")
        self.assertEqual(idx.load(), "db")
        self.assertEqual(idx.load(), "cache")

    def _old_library(self):
        did = db.x("INSERT INTO documents(key, path, sha1, title, status, has_pdf) VALUES ('k1','p','s1','t','ready',1)")
        db.insert_chunks(did, [(1, "old text", np.zeros(ai.DIM, dtype=np.float32).tobytes())])
        return did

    def test_fresh_library_records_current_model(self):
        index.check_model()
        self.assertEqual(db.get_meta("embed_model"), ai.EMBED_TAG)
        self.assertFalse(index.REINDEX_NEEDED.is_set())

    def test_library_from_other_model_blocks_search(self):
        self._old_library()  # no tag: built by the old local model
        index.check_model()
        self.assertTrue(index.REINDEX_NEEDED.is_set())
        index.READY.set()
        with self.assertRaises(index.ReindexNeeded):
            index.INDEX.search(np.zeros(ai.DIM, dtype=np.float32))

    def test_reindex_all_drops_old_vectors_and_queues_papers(self):
        did = self._old_library()
        index.check_model()
        with mock.patch.object(index, "enqueue") as enq:
            self.assertEqual(index.reindex_all(), 1)
        enq.assert_called_once_with(did)
        self.assertIsNone(db.q("SELECT 1 FROM chunks LIMIT 1", one=True))
        self.assertEqual(db.q("SELECT COUNT(*) n FROM chunks_fts WHERE chunks_fts MATCH 'old'", one=True)["n"], 0)
        self.assertEqual(db.get_meta("embed_model"), ai.EMBED_TAG)
        self.assertFalse(index.REINDEX_NEEDED.is_set())
        self.assertEqual(db.get_doc(did)["status"], "queued")

    def test_local_mode_keeps_library_of_all_local_version(self):
        self._old_library()  # no tag: indexed by the earlier all-local version
        with mock.patch.dict(SETTINGS, {"ai_provider": "local", "embed_model": "nomic-embed-text"}):
            index.check_model()
            self.assertFalse(index.REINDEX_NEEDED.is_set())
        index.check_model()  # back on Gemini: those vectors must not be searched
        self.assertTrue(index.REINDEX_NEEDED.is_set())

    def test_paper_embedded_across_a_provider_switch_is_queued_again(self):
        index.check_model()  # fresh library: Gemini's tag
        did = db.x("INSERT INTO documents(key, path, sha1, title, status, has_pdf) VALUES ('k2','x.pdf','s2','t','queued',1)")

        def embed_then_switch(texts, kind):
            SETTINGS["ai_provider"] = "local"  # the user switches in Settings while this PDF is embedded
            return np.ones((len(texts), ai.DIM), dtype=np.float32)
        with mock.patch.dict(SETTINGS, {}), \
                mock.patch("textutil.extract_pages", return_value=([(1, "text")], {}, "", "", 1)), \
                mock.patch("textutil.make_chunks", return_value=[(1, "some passage")]), \
                mock.patch("metadata.resolve", return_value={}), \
                mock.patch.object(ai, "embed", side_effect=embed_then_switch), \
                mock.patch.object(index, "enqueue") as enq:
            index._process(did)
        enq.assert_called_once_with(did)
        self.assertEqual(db.get_doc(did)["status"], "queued")
        self.assertIsNone(db.q("SELECT 1 FROM chunks WHERE doc_id=?", (did,), one=True))

    def test_paper_stored_while_the_index_loads_is_kept(self):
        import threading
        import time
        idx = index.INDEX
        with idx.lock:  # the worker is storing a paper while a load starts
            loader = threading.Thread(target=idx.load)
            loader.start()
            time.sleep(0.3)  # the load is now under way
            did = db.x("INSERT INTO documents(key, path, sha1, title, status, has_pdf) VALUES ('k3','y.pdf','s3','t','ready',1)")
            ids = db.insert_chunks(did, [(1, "new text", np.ones(ai.DIM, dtype=np.float32).tobytes())])
            idx.add(did, ids, np.ones((1, ai.DIM), dtype=np.float32))
        loader.join(10)
        self.assertIn(ids[0], idx.ids.tolist())

    def test_loading_an_empty_library_keeps_the_lock(self):
        lock = index.INDEX.lock
        index.INDEX.load()  # setUp emptied the library
        self.assertIs(index.INDEX.lock, lock)  # a new lock would let two threads change the index at once
        self.assertEqual(index.INDEX.mat.shape, (0, ai.DIM))

    def test_keyword_search_stays_inside_the_chosen_papers(self):
        import engine
        mine = db.x("INSERT INTO documents(key, path, sha1, title, status, has_pdf) VALUES ('k4','a.pdf','s4','t','ready',1)")
        other = db.x("INSERT INTO documents(key, path, sha1, title, status, has_pdf) VALUES ('k5','b.pdf','s5','t','ready',1)")
        zero = np.zeros(ai.DIM, dtype=np.float32).tobytes()
        db.insert_chunks(mine, [(1, "humidity lowers the response", zero)])
        db.insert_chunks(other, [(1, "humidity humidity response response", zero)])  # ranks higher library-wide
        ranked, _ = engine.candidates("humidity response", None, allowed={mine})
        self.assertEqual([did for did, _ in ranked], [mine])

    def test_a_passage_sharing_the_question_words_outranks_one_that_only_sounds_alike(self):
        import engine
        did = db.x("INSERT INTO documents(key, path, sha1, title, status, has_pdf) VALUES ('k6','c.pdf','s6','t','ready',1)")
        q, near, far = (np.zeros(ai.DIM, dtype=np.float32) for _ in range(3))
        q[0] = near[0] = 1.0
        far[0], far[1] = 0.6, 0.8  # meaning ranks it second
        alike, compared = db.insert_chunks(did, [(1, "sensor response rises in humid air", near.tobytes()),
                                                (4, "compared to previously reported sensors", far.tobytes())])
        index.INDEX.load()
        ranked, _ = engine.candidates("How does this compare with earlier studies?", q, allowed={did}, per_doc=2)
        # "compare" matches "compared" by its start; the cosine stays the meaning score
        self.assertEqual([(cid, round(s, 1)) for cid, s, _ in ranked[0][1]], [(compared, 0.6), (alike, 1.0)])

    def test_a_paper_added_twice_fills_one_slot_not_all(self):
        import engine
        v = np.zeros(ai.DIM, dtype=np.float32)
        v[0] = 1.0
        for n in range(3):
            did = db.x("INSERT INTO documents(key, path, sha1, title, status, has_pdf) VALUES (?,?,?,'t','ready',1)",
                       (f"d{n}", f"d{n}.pdf", f"sd{n}"))
            db.insert_chunks(did, [(1, "the same reference list", v.tobytes())])
        index.INDEX.load()
        ranked, _ = engine.candidates("reference list", v)
        self.assertEqual(sum(len(lst) for _, lst in ranked), 1)

    def test_switching_provider_in_settings_rechecks_index(self):
        from fastapi.testclient import TestClient
        import app
        with mock.patch.object(index, "model_changed") as changed, mock.patch.dict(SETTINGS, {}):
            c = TestClient(app.app, base_url=BASE)
            self.assertEqual(c.post("/api/settings", json={"ai_provider": "local"}).status_code, 200)
            changed.assert_called_once()
            self.assertEqual(c.post("/api/settings", json={"ai_provider": "cloud"}).status_code, 400)
            self.assertEqual(SETTINGS["ai_provider"], "local")


class IndexSearchTest(unittest.TestCase):
    def test_search_within_papers_ranks_inside_them(self):
        idx = index.VectorIndex()
        n = 300  # paper 1 owns 299 strong matches, paper 2 one weak match
        idx.ids, idx.doc_ids = np.arange(n, dtype=np.int64), np.array([1] * (n - 1) + [2], dtype=np.int64)
        idx.mat = np.zeros((n, ai.DIM), dtype=np.float32)
        idx.mat[:, 0] = [0.9] * (n - 1) + [0.1]
        qv = np.zeros(ai.DIM, dtype=np.float32)
        qv[0] = 1.0
        index.READY.set()
        index.REINDEX_NEEDED.clear()
        self.assertEqual([h[1] for h in idx.search(qv, k=80)], [1] * 80)  # paper 2 is far outside the top 80
        hits = idx.search(qv, k=80, allowed={2})
        self.assertEqual([(h[0], h[1]) for h in hits], [(n - 1, 2)])
        self.assertEqual(idx.search(qv, k=80, allowed=set()), [])


class LocalModeTest(unittest.TestCase):
    def setUp(self):
        p = mock.patch.dict(SETTINGS, {"ai_provider": "local", "embed_model": "nomic-embed-text",
                                      "ollama_model": "qwen-x"})
        p.start()
        self.addCleanup(p.stop)

    def test_search_vectors_come_from_ollama_with_task_prefix(self):
        sent = []

        def fake_post(url, json, timeout):
            sent.append((url, json))
            return mock.Mock(raise_for_status=lambda: None, json=lambda: {"embeddings": [[3.0, 4.0] + [0.0] * (ai.DIM - 2)]})
        with mock.patch.object(ai, "_http", mock.Mock(post=mock.Mock(side_effect=fake_post))), mock.patch.object(ai, "_client") as gemini:
            v = ai.embed(["humidity"], "query")
        gemini.assert_not_called()
        self.assertTrue(sent[0][0].endswith("/api/embed"))
        self.assertEqual(sent[0][1]["input"], ["search_query: humidity"])
        self.assertEqual(sent[0][1]["options"]["num_gpu"], 0)  # the GPU is kept for the answer model
        self.assertLess(sent[0][1]["options"]["num_thread"], os.cpu_count() or 2)  # never every core
        self.assertAlmostEqual(float(v[0][0]), 0.6, places=5)  # unit length, as the index expects

    def test_indexing_sends_small_batches_so_questions_do_not_wait(self):
        sizes = []

        def fake_post(url, json, timeout):
            sizes.append(len(json["input"]))
            return mock.Mock(raise_for_status=lambda: None, json=lambda: {"embeddings": [[1.0] * ai.DIM] * len(json["input"])})
        with mock.patch.object(ai, "_http", mock.Mock(post=mock.Mock(side_effect=fake_post))):
            self.assertEqual(ai.embed(["passage"] * 20, "document").shape, (20, ai.DIM))
        self.assertEqual(sizes, [8, 8, 4])

    def test_papers_are_indexed_without_a_gemini_key(self):
        import queue
        import threading
        done = threading.Event()

        def process(_id):
            done.set()
            raise SystemExit  # ends the worker thread quietly, so it never outlives this test's patches
        with mock.patch.dict(SETTINGS, {"gemini_api_key": ""}), \
                mock.patch.object(index, "_q", queue.Queue()), \
                mock.patch.object(index, "_process", side_effect=process):
            worker = threading.Thread(target=index._worker, daemon=True)
            worker.start()
            index._q.put(1)
            self.assertTrue(done.wait(1), "the paper waited for a Gemini key in local mode")
            worker.join(1)

    def test_ollama_is_started_when_it_is_not_running(self):
        import httpx
        ok = mock.Mock(raise_for_status=lambda: None, json=lambda: {"embeddings": [[1.0] * ai.DIM]})
        down = httpx.ConnectError("[WinError 10061] refused")
        with mock.patch.object(ai, "_http", mock.Mock(post=mock.Mock(side_effect=[down, ok]))), \
                mock.patch.object(ai, "wake_ollama", return_value=True) as wake:
            self.assertEqual(ai.embed(["x"], "query").shape, (1, ai.DIM))
        wake.assert_called_once()
        with mock.patch.object(ai, "_http", mock.Mock(post=mock.Mock(side_effect=down))), \
                mock.patch.object(ai, "wake_ollama", return_value=False):
            with self.assertRaises(ai.AIError) as e:
                ai.embed(["x"], "query")
        self.assertEqual(str(e.exception), ai.OLLAMA_DOWN)  # says what to do, not a socket error

    def test_answer_waits_for_ollama_to_start(self):
        import httpx

        class Resp:
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def raise_for_status(self): pass
            def iter_lines(self): return iter(['{"message": {"content": "hi"}}'])
        stream = mock.Mock(side_effect=[httpx.ConnectError("refused"), Resp()])
        with mock.patch.object(ai, "_http", mock.Mock(stream=stream)), \
                mock.patch.object(ai, "wake_ollama", return_value=True):
            self.assertEqual(ai._ollama("m", "s", "u", 100), "hi")
        self.assertEqual(stream.call_count, 2)

    def test_wake_starts_the_installed_ollama_app(self):
        root = Path(tempfile.mkdtemp())
        app = root / "Programs" / "Ollama" / "ollama app.exe"
        app.parent.mkdir(parents=True)
        app.write_bytes(b"")
        whisper = root / "whisper"  # ships its own ggml DLLs, which hide the GPU from Ollama
        whisper.mkdir()
        (whisper / "ggml-base.dll").write_bytes(b"")
        with mock.patch.dict(os.environ, {"LOCALAPPDATA": str(root), "PATH": os.pathsep.join([str(whisper), str(root)])}), \
                mock.patch.object(ai, "_ollama_answers", side_effect=[False, False, True]), \
                mock.patch.object(ai.subprocess, "Popen") as popen, mock.patch.object(ai.time, "sleep"):
            self.assertTrue(ai.wake_ollama())
        self.assertEqual(popen.call_args.args[0], [str(app)])
        self.assertEqual(popen.call_args.kwargs["env"]["PATH"], str(root))

    def test_wrong_vector_size_is_an_error(self):
        reply = mock.Mock(raise_for_status=lambda: None, json=lambda: {"embeddings": [[1.0] * 384]})
        with mock.patch.object(ai, "_http", mock.Mock(post=mock.Mock(return_value=reply))), self.assertRaises(ai.AIError):
            ai.embed(["x"])

    def test_answers_never_use_gemini(self):
        with mock.patch.object(ai, "_gemini") as gemini, \
                mock.patch.object(ai, "_ollama_stream", return_value=iter(["hi"])) as local:
            meta = {}
            self.assertEqual("".join(ai.chat_stream("s", "u", meta=meta)), "hi")
        gemini.assert_not_called()
        self.assertEqual((local.call_args.args[0], meta["provider"]), ("qwen-x", "qwen-x"))
        self.assertTrue(ai.health()["ok"])

    def test_settings_of_all_local_version_switch_to_local(self):
        import json as _json
        import config
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "settings.json"
            p.write_text(_json.dumps({"embed_model": "nomic-embed-text", "llm_model": "qwen-old", "port": 8765}), encoding="utf-8")
            with mock.patch.object(config, "SETTINGS_PATH", p):
                s = config.load_settings()
        self.assertEqual((s["ai_provider"], s["ollama_model"], s["embed_model"]), ("local", "qwen-old", "nomic-embed-text"))


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        import app
        cls.client = TestClient(app.app, base_url=BASE)

    def setUp(self):
        SETTINGS["gemini_api_key"] = ""
        self.addCleanup(SETTINGS.__setitem__, "gemini_api_key", "")

    def test_key_is_saved_but_never_returned_or_logged(self):
        r = self.client.post("/api/settings", json={"gemini_api_key": KEY})
        self.assertNotIn(KEY, r.text)
        self.assertTrue(r.json()["gemini_key_set"])
        r = self.client.get("/api/settings")
        self.assertNotIn(KEY, r.text)
        self.assertNotIn("gemini_api_key", r.json())
        self.assertEqual(SETTINGS["gemini_api_key"], KEY)
        log = Path(_TMP) / "access.log"
        self.assertNotIn(KEY, log.read_text(encoding="utf-8") if log.exists() else "")

    def test_saving_other_settings_keeps_the_key(self):
        self.client.post("/api/settings", json={"gemini_api_key": KEY})
        self.client.post("/api/settings", json={"gemini_api_key": "", "min_score": 60})
        self.assertEqual(SETTINGS["gemini_api_key"], KEY)

    def test_ai_route_without_key_is_409(self):
        r = self.client.post("/api/search-local", json={"text": "humidity and MXene"})
        self.assertEqual(r.status_code, 409)
        self.assertIn("Gemini API key", r.json()["detail"])

    def test_status_reports_key_without_revealing_it(self):
        SETTINGS["gemini_api_key"] = KEY
        r = self.client.get("/api/status")
        self.assertTrue(r.json()["ai"]["key_set"])
        self.assertNotIn(KEY, r.text)


SOURCES = [
    {"ref": "Lee et al. 2020", "page": 3, "text": "Response fell at high humidity.", "chunk_id": 1},
    {"ref": "Kim 2019", "page": 7, "text": "Ti3C2Tx detects NH3 at room temperature.", "chunk_id": 2},
]


class AskTest(unittest.TestCase):
    def setUp(self):
        import ask
        self.ask = ask
        p = mock.patch.object(ask, "retrieve", return_value=SOURCES)
        p.start()
        self.addCleanup(p.stop)

    def _reply(self, text):
        return mock.patch.object(ai, "chat_stream", side_effect=lambda *a, **k: iter([text]))

    def test_markers_become_paper_and_page(self):
        with self._reply("Humidity lowers the response [S1]. It senses NH3 [S2, S1]."):
            r = self.ask.ask("humidity?")
        self.assertEqual(r["answer"], "Humidity lowers the response [Lee et al. 2020, p. 3]. "
                                      "It senses NH3 [Kim 2019, p. 7; Lee et al. 2020, p. 3].")
        self.assertEqual([s["chunk_id"] for s in r["cited"]], [1, 2])

    def test_invalid_marker_is_dropped(self):
        with self._reply("Claim [S9]. Other claim [S2]."):
            r = self.ask.ask("q")
        self.assertEqual(r["answer"], "Claim. Other claim [Kim 2019, p. 7].")

    def test_answer_without_valid_citation_is_refused(self):
        with self._reply("MXenes are great [S9]."):
            self.assertEqual(self.ask.ask("q")["answer"], self.ask.NOT_FOUND)

    def test_model_refusal_passes_through(self):
        with self._reply(self.ask.NOT_FOUND):
            r = self.ask.ask("q")
        self.assertEqual((r["answer"], r["cited"]), (self.ask.NOT_FOUND, []))

    def test_refusal_about_one_paper_names_the_paper(self):
        with self._reply(self.ask.NOT_FOUND):
            self.assertEqual(self.ask.ask("q", allowed={7}, one_paper=True)["answer"], self.ask.PAPER_NOT_FOUND)
            # a collection that happens to hold one paper is still "your library"
            self.assertEqual(self.ask.ask("q", allowed={7})["answer"], self.ask.NOT_FOUND)

    def test_follow_up_sees_earlier_turns(self):
        with self._reply("At 80% it is 0.74% [S1].") as chat:
            r = self.ask.ask("and at 80%?", history=[("How does humidity change the response?", "It drops [Lee 2020, p. 3].")])
        self.assertEqual(self.ask.retrieve.call_args.args[0], "How does humidity change the response? and at 80%?")
        prompt = chat.call_args.args[1]
        # the earlier answer's own citation is dropped, so the model keeps using [Sn] labels
        self.assertIn("Q: How does humidity change the response?\nA: It drops.\n", prompt)
        self.assertNotIn("Lee 2020, p. 3", prompt)
        self.assertTrue(prompt.rstrip().endswith("Question: and at 80%?"))
        self.assertTrue(r["cited"])

    def test_api_passes_history_and_rejects_bad_history(self):
        from fastapi.testclient import TestClient
        import app
        c = TestClient(app.app, base_url=BASE)
        with mock.patch.object(self.ask, "ask", return_value={"answer": "x"}) as ask:
            turns = [{"q": f"q{i}", "a": f"a{i}"} for i in range(6)]
            self.assertEqual(c.post("/api/ask", json={"question": "q", "history": turns}).status_code, 200)
        self.assertEqual(ask.call_args.kwargs["history"], [(f"q{i}", f"a{i}") for i in range(2, 6)])
        for bad in ("text", [{"q": "x"}], [["q", "a"]], [{"q": 1, "a": "a"}]):
            self.assertEqual(c.post("/api/ask", json={"question": "q", "history": bad}).status_code, 400, bad)

    def test_one_refusal_is_retried(self):
        with mock.patch.object(ai, "chat_stream", side_effect=[iter([self.ask.NOT_FOUND]), iter(["Fine ", "[S1]."])]) as m:
            r = self.ask.ask("q")
        self.assertEqual(m.call_count, 2)
        self.assertEqual(r["answer"], "Fine [Lee et al. 2020, p. 3].")

    def test_two_refusals_give_up(self):
        with mock.patch.object(ai, "chat_stream", side_effect=lambda *a, **k: iter([self.ask.NOT_FOUND])) as m:
            self.assertEqual(self.ask.ask("q")["answer"], self.ask.NOT_FOUND)
        self.assertEqual(m.call_count, 2)

    def test_stream_sends_pieces_then_checked_answer(self):
        with mock.patch.object(ai, "chat_stream", side_effect=[iter([self.ask.NOT_FOUND]), iter(["Fine ", "[S1]."])]):
            evs = list(self.ask.ask_stream("q"))
        self.assertEqual([e["type"] for e in evs], ["sources", "delta", "reset", "delta", "delta", "done"])
        self.assertEqual(evs[-1]["answer"], "Fine [Lee et al. 2020, p. 3].")

    def test_stream_endpoint_reports_errors_in_stream(self):
        import json
        from fastapi.testclient import TestClient
        import app
        with mock.patch.object(ai, "chat_stream", side_effect=ai.DailyLimit("limit used up")):
            r = TestClient(app.app, base_url=BASE).post("/api/ask/stream", json={"question": "q"})
        evs = [json.loads(line) for line in r.text.splitlines()]
        self.assertEqual((r.status_code, evs[-1]), (200, {"type": "error", "detail": "limit used up"}))

    def test_short_ref(self):
        self.assertEqual(self.ask.short_ref({"authors": [{"family": "Lee"}, {"family": "Park"}], "year": 2020}),
                         "Lee & Park 2020")
        self.assertEqual(self.ask.short_ref({"authors": [], "title": "A paper", "year": None}), "A paper")

    def test_api_rejects_empty_question(self):
        from fastapi.testclient import TestClient
        import app
        self.assertEqual(TestClient(app.app, base_url=BASE).post("/api/ask", json={"question": "  "}).status_code, 400)

    def test_ask_this_paper_searches_only_that_paper(self):
        from fastapi.testclient import TestClient
        import app
        c = TestClient(app.app, base_url=BASE)
        with mock.patch.object(self.ask, "ask", return_value={"answer": "x"}) as ask:
            self.assertEqual(c.post("/api/ask", json={"question": "q", "doc_id": 7}).status_code, 200)
        self.assertEqual((ask.call_args.kwargs["allowed"], ask.call_args.kwargs["one_paper"]), ({7}, True))
        self.assertEqual(c.post("/api/ask", json={"question": "q", "doc_id": "seven"}).status_code, 400)



class UploadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        import app
        cls.app, cls.client = app, TestClient(app.app, base_url=BASE)

    def _post(self, data, name="paper.pdf", result=None):
        with mock.patch.object(index, "add_paths", return_value=result or {"added": 1}) as m:
            r = self.client.post("/api/upload", params={"name": name}, content=data)
        return r, m

    def test_pdf_is_saved_inside_the_upload_folder(self):
        r, m = self._post(b"%PDF-1.7 test", name="..\\..\\evil name?.pdf")
        self.assertEqual(r.status_code, 200)
        saved = Path(m.call_args[0][0][0])
        self.assertEqual(saved.parent, self.app.UPLOAD_DIR)
        self.assertEqual(saved.name, "evil name_.pdf")
        self.assertEqual(saved.read_bytes(), b"%PDF-1.7 test")

    def test_same_name_gets_a_new_file(self):
        _, a = self._post(b"%PDF-1 a", name="same.pdf")
        _, b = self._post(b"%PDF-1 b", name="same.pdf")
        self.assertNotEqual(a.call_args[0][0][0], b.call_args[0][0][0])

    def test_not_a_pdf_is_rejected(self):
        r, m = self._post(b"MZ\x90\x00 an exe")
        self.assertEqual(r.status_code, 400)
        m.assert_not_called()

    def test_too_big_is_rejected(self):
        with mock.patch.object(self.app, "UPLOAD_MAX", 10):
            r, m = self._post(b"%PDF-" + b"x" * 20)
        self.assertEqual(r.status_code, 413)
        m.assert_not_called()

    def test_duplicate_copy_is_removed(self):
        r, m = self._post(b"%PDF-1 dup", name="dup.pdf", result={"duplicate": 1})
        self.assertEqual(r.json(), {"duplicate": 1})
        self.assertFalse(Path(m.call_args[0][0][0]).exists())


class SecurityTest(unittest.TestCase):
    """Each test fails on the code as inherited."""

    @classmethod
    def setUpClass(cls):
        from fastapi.testclient import TestClient
        import app
        cls.app, cls.client = app, TestClient(app.app, base_url=BASE)

    def test_other_website_cannot_post(self):
        r = self.client.post("/api/export", json={"format": "bib"}, headers={"Origin": "https://evil.example"})
        self.assertEqual(r.status_code, 403)

    def test_own_page_and_non_browser_can_post(self):
        self.assertEqual(self.client.post("/api/export", json={"format": "bib"}, headers={"Origin": BASE}).status_code, 200)
        self.assertEqual(self.client.post("/api/export", json={"format": "bib"}).status_code, 200)

    def test_foreign_host_is_refused(self):  # DNS rebinding: evil.example resolving to 127.0.0.1
        from fastapi.testclient import TestClient
        r = TestClient(self.app.app, base_url="http://evil.example:8765").get("/api/documents")
        self.assertEqual(r.status_code, 403)

    def test_export_never_writes_a_client_path(self):
        target = Path(_TMP) / "pwned.txt"
        r = self.client.post("/api/export", json={"format": "bib", "path": str(target)})
        self.assertIn("text", r.json())
        self.assertFalse(target.exists())

    def test_network_path_is_refused(self):
        r = self.client.post("/api/add-path", json={"path": r"\\attacker\share"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(self.client.post("/api/import", json={"path": r"\\attacker\share\x.bib"}).status_code, 400)
        r = self.client.post("/api/settings", json={"watched_folders": [r"\\attacker\share"]})
        self.assertEqual(r.status_code, 400)

    def test_pages_cannot_be_framed_by_other_sites(self):  # clickjacking
        self.assertEqual(self.client.get("/api/documents").headers["x-frame-options"], "DENY")

    def test_no_api_key_is_sent_to_the_page(self):
        self.client.post("/api/settings", json={"s2_api_key": "s2-secret"})
        s = self.client.get("/api/settings").json()
        self.assertNotIn("s2-secret", str(s))
        self.assertTrue(s["s2_key_set"])
        self.client.post("/api/settings", json={"s2_api_key": "", "min_score": 60})  # empty field keeps the key
        self.assertTrue(self.client.get("/api/settings").json()["s2_key_set"])

    def test_only_web_links_from_online_records(self):
        import online
        self.assertEqual(online.web_url("javascript:alert(1)"), "")
        self.assertEqual(online.web_url(" https://x.org/a.pdf"), "https://x.org/a.pdf")

    def test_highlight_colour_must_be_a_known_one(self):
        r = self.client.post("/api/annotations", json={"doc_id": 1, "page": 1, "color": 'x" onmouseover="alert(1)'})
        self.assertEqual(r.status_code, 400)

    def test_bibliography_escapes_initials_and_year(self):
        import styles
        html = styles.bib_entry("apa", {"authors": [{"family": "Lee", "given": "<script>"}], "year": "<b>x",
                                        "title": "T"})
        self.assertNotIn("<script", html)
        self.assertNotIn("<b>", html)

    def test_year_is_stored_as_a_number(self):
        did = db.x("INSERT INTO documents(key, title, authors, has_pdf, status) VALUES ('y1','t','[]',0,'metadata')")
        db.update_doc(did, year="2021-05-03")
        self.assertEqual(db.get_doc(did)["year"], 2021)
        db.update_doc(did, year="<img src=x onerror=alert(1)>")
        self.assertIsNone(db.get_doc(did)["year"])

    def test_settings_are_type_checked(self):
        before = dict(SETTINGS)
        r = self.client.post("/api/settings", json={"use_llm": False, "min_score": "\"><img src=x>"})
        self.assertEqual(r.status_code, 400)
        self.assertEqual(SETTINGS["use_llm"], before["use_llm"])  # nothing applied
        r = self.client.post("/api/settings", json={"online_sources": {"arxiv": True, "<img>": True}})
        self.assertNotIn("<img>", r.json()["online_sources"])
        self.assertEqual(self.client.post("/api/settings", json={"default_style": "x"}).status_code, 400)

    def test_bib_import_links_only_pdfs(self):
        import bibapi
        exe = Path(_TMP) / "tool.exe"
        exe.write_bytes(b"MZ")
        with mock.patch.object(bibapi.bibio, "parse_any", return_value=[{"title": "Exe paper", "files": [str(exe)]}]):
            r = self.client.post("/api/import", json={"text": "x", "filename": "a.bib"})
        self.assertEqual(r.json()["pdf_linked"], 0)
        self.assertIsNone(db.q("SELECT 1 FROM documents WHERE path=?", (str(exe),), one=True))

    def test_open_refuses_non_pdf(self):
        exe = Path(_TMP) / "tool2.exe"
        exe.write_bytes(b"MZ")
        did = db.x("INSERT INTO documents(key, path, title, authors, has_pdf, status) VALUES ('e2',?,'t','[]',1,'ready')",
                   (str(exe),))
        with mock.patch.object(self.app.os, "startfile", create=True) as sf:
            r = self.client.post(f"/api/documents/{did}/open")
        self.assertEqual(r.status_code, 400)
        sf.assert_not_called()


    def test_lookup_doi_needs_a_doi(self):
        did = db.x("INSERT INTO documents(key, path, title, authors, has_pdf, status) VALUES ('d9','x.pdf','t','[]',0,'ready')")
        self.assertEqual(self.client.post(f"/api/documents/{did}/lookup-doi", json={}).status_code, 400)

    def test_future_year_in_pdf_text_is_ignored(self):
        import metadata
        md = metadata.local_metadata({}, {}, "Published 2021. Cited by 2045 2045 2045.", "p.pdf")
        self.assertEqual(md["year"], 2021)


class OllamaFallbackTest(unittest.TestCase):
    def _gemini_fails(self, exc):
        return mock.patch.object(ai, "_gemini", side_effect=exc)

    def test_daily_limit_falls_back_to_local_model(self):
        with self._gemini_fails(ai.DailyLimit("out")), mock.patch.object(ai, "ollama_model", return_value="qwen"),                 mock.patch.object(ai, "_ollama_stream", return_value=iter(["local ", "answer"])) as loc:
            self.assertEqual(ai.chat_text("sys", "user"), "local answer")
        self.assertEqual(ai.last_provider(), "qwen (local)")
        self.assertEqual(loc.call_args.args[0], "qwen")

    def test_json_schema_goes_to_local_model(self):
        schema = {"type": "object"}
        with self._gemini_fails(ai.AIError("503")), mock.patch.object(ai, "ollama_model", return_value="qwen"),                 mock.patch.object(ai, "_ollama_stream", return_value=iter(['{"a": 1}'])) as loc:
            self.assertEqual(ai.chat_json("s", "u", schema), {"a": 1})
        self.assertIs(loc.call_args.args[4], schema)

    def test_no_local_model_keeps_gemini_error(self):
        with self._gemini_fails(ai.DailyLimit("out")), mock.patch.object(ai, "ollama_model", return_value=None):
            with self.assertRaises(ai.DailyLimit):
                ai.chat_text("s", "u")

    def test_missing_key_is_not_hidden_by_fallback(self):
        with self._gemini_fails(ai.NoKey("add key")), mock.patch.object(ai, "_ollama_stream") as loc:
            with self.assertRaises(ai.NoKey):
                ai.chat_text("s", "u")
        loc.assert_not_called()

    def test_local_model_retries_without_full_gpu(self):
        calls = []

        class Resp:
            def __init__(self, ok): self.ok = ok
            def __enter__(self): return self
            def __exit__(self, *a): return False
            def raise_for_status(self):
                if not self.ok:
                    raise RuntimeError("out of GPU memory")
            def iter_lines(self): return iter(['{"message": {"content": "hi"}}', '{"done": true}'])

        def fake_stream(method, url, json, timeout):
            calls.append(dict(json["options"]))
            return Resp(ok="num_gpu" not in json["options"])
        with mock.patch.object(ai, "_http", mock.Mock(stream=mock.Mock(side_effect=fake_stream))):
            self.assertEqual(ai._ollama("m", "s", "u", 100), "hi")
        self.assertEqual([c.get("num_gpu") for c in calls], [99, None])

    def test_fallback_can_be_switched_off(self):
        with mock.patch.dict(SETTINGS, {"ollama_fallback": False}):
            self.assertIsNone(ai.ollama_model())

    def test_question_without_embeddings_uses_keyword_search(self):
        import ask
        import engine
        with mock.patch.object(ai, "embed", side_effect=ai.DailyLimit("out")),                 mock.patch.object(engine, "candidates", return_value=([], {})) as cand:
            self.assertEqual(ask.retrieve("humidity"), [])
        self.assertIsNone(cand.call_args.args[1])

    def test_one_paper_question_gets_its_opening_and_more_than_two_passages(self):
        import ask
        engine = ask.engine
        hits = [(7, [(30, 0.9, 0.03), (31, 0.8, 0.02), (1, 0.7, 0.01)])]  # chunk 1 is also an opening passage: listed once
        rows = {i: {"id": i, "page": 4, "text": f"t{i}"} for i in (30, 31, 1)}
        head = [{"id": 1, "doc_id": 7, "page": 1, "text": "abstract"}, {"id": 2, "doc_id": 7, "page": 1, "text": "intro"}]
        with mock.patch.object(ai, "embed", side_effect=ai.DailyLimit("out")), \
                mock.patch.object(engine, "candidates", return_value=(hits, rows)) as cand, \
                mock.patch.object(ask.db, "q", return_value=head), \
                mock.patch.object(ask.db, "get_doc", return_value={"id": 7, "title": "T", "authors": [], "year": 2020}):
            out = ask.retrieve("What is the main finding?", k=6, allowed={7}, one_paper=True)
            plain = ask.retrieve("What is the main finding?", k=6, allowed={7})  # Ask tab, one-paper collection
        self.assertEqual(cand.call_args_list[0].kwargs["per_doc"], 6)
        self.assertEqual([s["chunk_id"] for s in out], [1, 2, 30, 31])
        self.assertEqual([s["match"] for s in out], ["opening", "opening", "keywords", "keywords"])
        self.assertEqual(cand.call_args.kwargs["per_doc"], 2)
        self.assertNotIn("opening", [s["match"] for s in plain])

    def test_find_references_without_embeddings_uses_shared_words(self):
        import engine
        passage = "Unrelated opening sentence about something else entirely. Humidity strongly lowers the sensor response of MXene films."
        rows = {10: {"text": passage, "page": 3}}
        with mock.patch.object(ai, "embed", side_effect=ai.DailyLimit("out")), \
                mock.patch.object(engine, "candidates", return_value=([(1, [(10, 0.5, 0.01)])], rows)) as cand, \
                mock.patch.object(engine.db, "get_doc", return_value={"id": 1, "title": "T"}):
            out = engine.local_search("Humidity lowers the response of MXene sensor films.")
        self.assertIsNone(cand.call_args.args[1])
        self.assertEqual(out[0]["match"], "keywords")
        self.assertEqual(out[0]["page"], 3)
        self.assertIn("Humidity", out[0]["evidence"])
        self.assertGreaterEqual(out[0]["similarity"], 30)


class StartTest(unittest.TestCase):
    def test_start_skips_the_https_check_when_nothing_runs(self):
        import desktop
        import launcher
        # a refused HTTPS connection to localhost costs about 4 s on Windows: it must not happen at every start
        with mock.patch.object(launcher, "port_busy", return_value=False), \
                mock.patch.object(desktop.httpx, "Client", side_effect=AssertionError("HTTPS check made")):
            self.assertFalse(desktop.already_running())


if __name__ == "__main__":
    unittest.main()
