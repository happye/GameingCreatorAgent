"""E4 paired ranking probe. No source media, downloads, model calls or production writes."""

import argparse
import json
import math
import statistics
import tempfile
from pathlib import Path
from time import perf_counter

import numpy as np
from e4_vector_scale import DIM, ROOT, SPACE, Embedding, _unit, retrieval


def fixture(size: int) -> tuple[np.ndarray, np.ndarray]:
    # The 100 best hits are ineligible. Two nearly equal rows straddle two exact ties.
    rng = np.random.default_rng(20261214)
    matrix = _unit(rng, size)
    query = np.zeros(DIM)
    query[0] = 1
    matrix[:100] = query
    for index, value in enumerate((0.9, 0.900000001, 0.9, 0.899999999), 100):
        matrix[index] = 0
        matrix[index, :2] = value, math.sqrt(1 - value**2)
    return matrix, query


def reference(matrix: np.ndarray, query: np.ndarray) -> np.ndarray:
    q = Embedding("query", SPACE, tuple(query.tolist()), "q")
    return np.array(
        [
            retrieval._cosine(q, Embedding(str(i), SPACE, tuple(row.tolist()), "p"))
            for i, row in enumerate(matrix)
        ]
    )


def scores(matrix: np.ndarray, query: np.ndarray) -> np.ndarray:
    return np.clip(np.einsum("ij,j->i", matrix, query), -1, 1)


def order(values: np.ndarray) -> np.ndarray:
    # Fixed-width ascending IDs in this fixture. Filter before any cutoff.
    eligible = np.arange(100, len(values))
    return eligible[np.argsort(-values[eligible], kind="stable")]


def compare(values: np.ndarray, baseline: np.ndarray) -> dict:
    expected, actual = order(baseline), order(values)
    if expected[:4].tolist() != [101, 100, 102, 103]:
        raise AssertionError("reference lost a tie or filtered candidate")
    diff = float(np.max(np.abs(values - baseline)))
    return {
        "maxAbsDelta": diff,
        "rankMismatches": int(np.count_nonzero(expected != actual)),
        "firstEligible": actual[:4].tolist(),
        "exactTieStable": bool(np.where(actual == 100)[0][0] < np.where(actual == 102)[0][0]),
        "passed": bool(diff <= 1e-5 and np.array_equal(expected, actual)),
    }


def stats(timings: list[float]) -> dict:
    return {
        "p50Ms": round(statistics.median(timings) * 1000, 3),
        "p95Ms": round(sorted(timings)[math.ceil(len(timings) * 0.95) - 1] * 1000, 3),
    }


def measure(
    path: Path,
    source: np.ndarray,
    query: np.ndarray,
    baseline: np.ndarray,
    dtype: type,
    repeats: int,
) -> dict:
    started = perf_counter()
    matrix = source.astype(dtype, copy=False)
    q = query.astype(dtype)
    np.save(path, matrix)
    rebuild = perf_counter() - started
    cold, warm, ranked = [], [], []
    for _ in range(repeats):
        started = perf_counter()
        reopened = np.load(path, mmap_mode="r", allow_pickle=False)
        scan = scores(reopened, q)
        cold.append(perf_counter() - started)
        del reopened
        started = perf_counter()
        values = scores(matrix, q)
        warm.append(perf_counter() - started)
        order(values)
        ranked.append(perf_counter() - started)
    if not np.array_equal(values, scan):
        raise AssertionError("reopened scores differ")
    target = np.load(path, mmap_mode="r+", allow_pickle=False)
    started = perf_counter()
    target[-1] = matrix[0]
    target.flush()
    update = perf_counter() - started
    del target
    if not np.array_equal(np.load(path, mmap_mode="r")[-1], matrix[0]):
        raise AssertionError("row update did not persist")
    return {
        "dtype": str(matrix.dtype),
        "matrixBytes": matrix.nbytes,
        "scoresBytes": values.nbytes,
        "fileBytes": path.stat().st_size,
        "rebuildMs": round(rebuild * 1000, 3),
        "updateOneRowFlushMs": round(update * 1000, 3),
        "reopenScan": stats(cold),
        "residentScan": stats(warm),
        "residentScanWithOrdering": stats(ranked),
        "equivalence": compare(values, baseline),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", default="1000,10000,20000,50000,100000")
    parser.add_argument("--repeats", type=int, default=20)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    sizes = [int(n) for n in args.sizes.split(",")]
    if not sizes or min(sizes) < 104 or max(sizes) > 100000 or args.repeats < 1:
        parser.error("Use 104–100000 rows and positive repeats.")
    results = []
    (ROOT / ".cache").mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache") as raw:
        for size in sizes:
            matrix, query = fixture(size)
            start = perf_counter()
            baseline = reference(matrix, query)
            scalar_ms = round((perf_counter() - start) * 1000, 3)
            for dtype in (np.float32, np.float64):
                row = measure(
                    Path(raw) / "vectors.npy", matrix, query, baseline, dtype, args.repeats
                )
                results.append({"rows": size, "scalarConstructionAndCosineMs": scalar_ms, **row})
            del matrix
    result = {
        "schemaVersion": "e4-paired-v1",
        "seed": 20261214,
        "numpy": np.__version__,
        "repeats": args.repeats,
        "dimension": DIM,
        "synthetic": True,
        "results": results,
        "scope": "One fixed query. Reopen uses OS cache. Array bytes exclude process overhead. No full query or media IO.",
    }
    text = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        args.output.write_text(text + "\n", encoding="utf8")
    else:
        print(text)


if __name__ == "__main__":
    main()
