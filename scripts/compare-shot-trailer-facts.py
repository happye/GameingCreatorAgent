"""Compare query ranking on the same captions grouped by event and by individual fact."""

import asyncio
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("contrast-shot-trailer.py")))
verify, lib = s["verify"], s["lib"]


async def main(folder):
    ref = verify(folder / "contrast.json")
    data = verify(folder.parent / "review.json")
    assert lib["sha"](folder.parent / "review.json") == ref["source"]
    queries = [x["query"] for x in ref["rows"]]
    events = data["events"]
    facts = ["passage: " + f for e in events for f in e["facts"]]
    starts = np.cumsum([0] + [len(e["facts"]) for e in events])
    assert np.all(np.diff(starts) > 0)
    engine = s["replay"]()
    assert str(engine.engine.space) == ref["space"]
    for i in range(0, len(facts + queries), 48):
        await engine.prepare((queries + facts)[i : i + 48])
    assert [engine.emb[q].text_hash for q in queries] == [x["hash"] for x in ref["rows"]]
    score = s["score"]
    sim = score(engine.emb, queries) @ score(engine.emb, facts).T
    out = Path(mkdtemp(dir=folder, prefix="facts-"))
    print(out, len(facts))
    modes = {
        "event": np.array([x["scores"] for x in ref["rows"]]),
        "max": np.maximum.reduceat(sim, starts[:-1], axis=1),
        "mean": np.add.reduceat(sim, starts[:-1], axis=1) / np.diff(starts),
    }
    rows = {}
    for mode, matrix in modes.items():
        top = np.argsort(-matrix, axis=1, kind="stable")[:, :10].tolist()
        if mode == "event":
            assert top == [r["top"] for r in ref["rows"]]
        pairs = []
        for i, c in enumerate(ref["contrasts"]):
            a, b = 2 * i, 2 * i + 1
            m = c["matched"]
            pairs.append(
                dict(
                    shared=len(set(top[a]) & set(top[b])),
                    wins=sum(float(matrix[a, j]) > float(matrix[b, j]) for j in m),
                    left=len(set(top[a]) & set(m)),
                    right=len(set(top[b]) & set(m)),
                )
            )
        rows[mode] = dict(top=top, pairs=pairs, scores=matrix.tolist())
        print(mode, {k: sum(r[k] for r in pairs) for k in pairs[0]}, [r[0] for r in top[-5:]])
    lib["save"](
        out / "facts.json",
        dict(
            schemaVersion=1,
            source=lib["sha"](folder / "contrast.json"),
            modes=rows,
            hashes=[engine.emb[t].text_hash for t in facts],
            best=[
                [int(np.argmax(row[a:b])) for a, b in zip(starts[:-1], starts[1:], strict=True)]
                for row in sim
            ],
        ),
    )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
