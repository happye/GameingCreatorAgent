"""Minimize subtitle moves among lanes tied for each sentence's best planning evidence."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("score-shot-subtitle-space.py")))
read, sha = s["read"], s["sha"]


def peers(rows, preferred, metric="exact"):
    scores = []
    for k in range(3):
        samples = [r["hits"][k] for r in rows if r["role"] == "plan"]
        assert len(samples) == 3
        scores.append((sum(x >= 12 for x in samples), sum(samples)))
    if metric == "area":
        return [i for i, x in enumerate(scores) if x == min(scores)]
    return [
        i
        for i in range(3)
        if all(r["hits"][i] == r["hits"][preferred] for r in rows if r["role"] == "plan")
    ]


def stable(options):
    paths = {None: (0, 0, [])}
    for allowed in options:
        paths = {
            k: min(
                (jumps + int(prev is not None and prev != k), height + k, path + [k])
                for prev, (jumps, height, path) in paths.items()
            )
            for k in allowed
        }
    return min(paths.values())[2]


def main(folder, metric="exact"):
    assert metric in ("area", "exact")
    out = Path(mkdtemp(dir=folder, prefix="peers-"))
    print(out, flush=True)
    for game in ("atom", "town"):
        d = read(folder / (game + ".json"))
        rows = d["rows"]
        options = [
            peers([r for r in rows if r["line"] == i], d["plans"]["local"]["lanes"][i - 1], metric)
            for i in range(1, len(rows) // 5 + 1)
        ]
        selected = stable(options)
        result = s["summary"](rows, selected)
        local = d["plans"]["local"]["lanes"]
        print(
            game,
            result,
            [i + 1 for i, (k, j) in enumerate(zip(local, selected, strict=True)) if k != j],
        )
        s["s"]["s"]["lib"]["save"](
            out / (game + ".json"),
            dict(
                schemaVersion=1, source=sha(folder / (game + ".json")), options=options, plan=result
            ),
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]), *sys.argv[2:])
