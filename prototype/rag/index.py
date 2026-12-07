"""Embed chunks, store them in a FAISS index, and search it."""
import json
from functools import lru_cache
from pathlib import Path

import faiss
import numpy as np

EMBED_MODEL = "sentence-transformers/all-MiniLM-L6-v2"
DATA_DIR = Path(__file__).resolve().parent.parent / "data"


@lru_cache(maxsize=1)
def _model():
    from sentence_transformers import SentenceTransformer
    return SentenceTransformer(EMBED_MODEL)


def embed(texts):
    """Unit-length float32 vectors, so inner product equals cosine similarity."""
    vectors = _model().encode(list(texts), batch_size=64, normalize_embeddings=True,
                              show_progress_bar=len(texts) > 200)
    return np.asarray(vectors, dtype="float32")


def build(chunks, embed_fn=embed):
    vectors = embed_fn([c["text"] for c in chunks])
    index = faiss.IndexFlatIP(vectors.shape[1])
    index.add(vectors)
    return index


def save(index, chunks, data_dir=DATA_DIR):
    data_dir = Path(data_dir)
    data_dir.mkdir(parents=True, exist_ok=True)
    # Write both under temp names first, so a stopped build never leaves a new index beside old chunks.
    faiss.write_index(index, str(data_dir / "index.faiss.tmp"))
    (data_dir / "chunks.json.tmp").write_text(json.dumps(chunks, ensure_ascii=False), encoding="utf-8")
    (data_dir / "index.faiss.tmp").replace(data_dir / "index.faiss")
    (data_dir / "chunks.json.tmp").replace(data_dir / "chunks.json")


def load(data_dir=DATA_DIR):
    data_dir = Path(data_dir)
    index_file = data_dir / "index.faiss"
    if not index_file.exists():
        raise FileNotFoundError("No index found. Run: python build_index.py <pdf folder>")
    chunks = json.loads((data_dir / "chunks.json").read_text(encoding="utf-8"))
    built = faiss.read_index(str(index_file))
    if built.ntotal != len(chunks):
        raise RuntimeError("Index and chunks.json do not match. Run: python build_index.py <pdf folder>")
    return built, chunks


def search(index, chunks, question, k=5, embed_fn=embed):
    """Top-k chunks for the question, best first, each with a 'score'."""
    k = min(k, index.ntotal)
    scores, ids = index.search(embed_fn([question]), k)
    return [{**chunks[i], "score": float(s)} for s, i in zip(scores[0], ids[0]) if i >= 0]
