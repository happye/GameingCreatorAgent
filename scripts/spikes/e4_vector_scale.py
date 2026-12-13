"""Spike E4: measure the real warm semantic-search path against a matrix scan (no model, no network).

Question: at what corpus size does the current per-document path (one JSON cache file read,
validation, `Embedding` construction and pure-Python `_cosine`) stop being interactive, and does a
plain contiguous float32 matrix scan postpone the need for an ANN index or a vector database?

The real code is exercised as is: `LocalEmbeddingProvider._cache/_cached` (cache envelope format)
and `retrieval._cosine`. Only the ONNX model is skipped, because a warm search reads every passage
vector from that cache. Vectors are random unit vectors; similarity values are meaningless here and
only timing, memory and disk use are reported.

Run: .venv/Scripts/python.exe -B scripts/spikes/e4_vector_scale.py [--sizes 1000,5000,20000]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import statistics
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gamingcreator.application import retrieval  # noqa: E402
from gamingcreator.domain.models import Embedding, EmbeddingSpace  # noqa: E402
from gamingcreator.infrastructure.local_embeddings import (  # noqa: E402
    LocalEmbeddingProvider,
    LocalEmbeddingSettings,
)

DIM = 384
SPACE = EmbeddingSpace("local-onnx-e5", "Xenova/multilingual-e5-small", "spike:e4", DIM, "l2")


def _provider(repository: Path) -> LocalEmbeddingProvider:
    settings = LocalEmbeddingSettings(repository, (), SPACE.model, "spike:e4", DIM)
    provider = LocalEmbeddingProvider(repository, settings)
    provider.space = SPACE
    (repository / ".cache/embeddings").mkdir(parents=True, exist_ok=True)
    return provider


def _unit(rng: np.random.Generator, count: int) -> np.ndarray:
    matrix = rng.standard_normal((count, DIM)).astype(np.float64)
    matrix /= np.linalg.norm(matrix, axis=1, keepdims=True)
    return matrix


def _real_warm_path(provider: LocalEmbeddingProvider, texts: list[str], query: Embedding) -> float:
    started = time.perf_counter()
    for index, text in enumerate(texts):
        vector = provider._cached(text)
        if vector is None:
            raise RuntimeError("cache miss in warm path")
        document = Embedding(
            f"doc:{index}", SPACE, vector, hashlib.sha256(text.encode()).hexdigest()
        )
        retrieval._cosine(query, document)
    return time.perf_counter() - started


def _matrix_path(path: Path, query: np.ndarray, top_k: int = 100) -> tuple[float, float]:
    started = time.perf_counter()
    matrix = np.load(path, mmap_mode="r")
    load = time.perf_counter() - started
    scores = matrix @ query.astype(np.float32)
    top = np.argpartition(-scores, min(top_k, len(scores) - 1))[:top_k]
    top[np.argsort(-scores[top])]
    return load, time.perf_counter() - started


def _directory_bytes(path: Path) -> int:
    return sum(item.stat().st_size for item in path.iterdir())


def measure_real(size: int, rng: np.random.Generator, repeats: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as raw:
        repository = Path(raw)
        provider = _provider(repository)
        vectors = _unit(rng, size)
        texts = [f"passage: event {index}" for index in range(size)]
        started = time.perf_counter()
        for text, vector in zip(texts, vectors, strict=True):
            provider._cache(text, tuple(float(v) for v in vector))
        write_seconds = time.perf_counter() - started
        query_vector = tuple(float(v) for v in _unit(rng, 1)[0])
        query = Embedding("query", SPACE, query_vector, "q")
        runs = [_real_warm_path(provider, texts, query) for _ in range(repeats)]
        cache = repository / ".cache/embeddings"
        return {
            "documents": size,
            "cacheFiles": len(list(cache.iterdir())),
            "cacheBytes": _directory_bytes(cache),
            "coldWriteSeconds": round(write_seconds, 3),
            "warmSearchSeconds": [round(value, 3) for value in runs],
            "warmSearchMedianSeconds": round(statistics.median(runs), 3),
        }


def measure_matrix(size: int, rng: np.random.Generator, repeats: int) -> dict[str, object]:
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as raw:
        path = Path(raw) / "vectors.npy"
        np.save(path, _unit(rng, size).astype(np.float32))
        query = _unit(rng, 1)[0]
        timings = [_matrix_path(path, query) for _ in range(repeats)]
        totals = sorted(total for _, total in timings)
        return {
            "documents": size,
            "fileBytes": path.stat().st_size,
            "searchMedianMs": round(statistics.median(totals) * 1000, 2),
            "searchP95Ms": round(totals[max(0, int(len(totals) * 0.95) - 1)] * 1000, 2),
        }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", default="1000,5000,20000")
    parser.add_argument("--matrix-sizes", default="1000,10000,100000,1000000")
    parser.add_argument("--output")
    args = parser.parse_args()
    (ROOT / ".cache").mkdir(exist_ok=True)
    rng = np.random.default_rng(20261211)
    real = [measure_real(int(size), rng, 3) for size in args.sizes.split(",")]
    matrix = [measure_matrix(int(size), rng, 20) for size in args.matrix_sizes.split(",")]
    per_doc_ms = [row["warmSearchMedianSeconds"] * 1000 / row["documents"] for row in real]
    result = {
        "spike": "e4-vector-scale",
        "machine": {"python": sys.version.split()[0], "numpy": np.__version__},
        "realWarmPath": real,
        "realWarmPerDocumentMs": round(statistics.median(per_doc_ms), 4),
        "matrixScan": matrix,
        "note": "Random unit vectors; timing only. Real path = per-document JSON cache read + "
        "validation + Embedding + retrieval._cosine, as every warm search does today.",
    }
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
