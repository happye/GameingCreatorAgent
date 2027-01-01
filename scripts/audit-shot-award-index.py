"""Hold order, grammar, prompt and model constant. Change only per-item numbering."""

import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("score-shot-award.py")))
read, sha = s["read"], s["sha"]


def audit(root, indexed, plain):
    left = read(indexed / "plan.json")
    right = read(plain / "plan.json")
    assert dict(left, numbered=False) == right and left.get("numbered", True)
    for j, g in enumerate(left["groups"]):
        assert len(g) == 1
        text = g[0][2]
        a, b = [read(p / f"batch-{j}.json")["prompt"] for p in [indexed, plain]]
        assert (
            a.replace(
                json.dumps([[0, text]], ensure_ascii=False),
                json.dumps([[text]], ensure_ascii=False),
            )
            == b
            and a != b
        )
    rows = read(root / "sentences.json")["rows"]
    results = [s["predictions"](root, p, "binary") for p in [indexed, plain]]
    summary = [s["report"](rows, x["pred"]) for x in results]
    changes = [
        i
        for i, (a, b) in enumerate(zip(results[0]["pred"], results[1]["pred"], strict=True))
        if a != b
    ]
    print(len(rows), len(changes), summary, round(results[1]["seconds"], 2))
    return dict(input=sha(root / "sentences.json"), runs=results, summary=summary, changes=changes)


def main(root, a, b, pairs, c, d):
    result = [audit(root, a, b), audit(pairs, c, d)]
    out = Path(mkdtemp(dir=root, prefix="index-"))
    s["pr"]["save"](out / "index.json", dict(schemaVersion=1, reports=result))
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
