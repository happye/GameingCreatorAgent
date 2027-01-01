"""Measure order dependence with the identical model, examples, prompt and constrained grammar."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("score-shot-award.py")))
read, sha = s["read"], s["sha"]


def verify(plans):
    base, reverse, alone = plans
    for p in plans:
        assert all(p[k] == base[k] for k in ("identity", "template", "inputs", "args"))
        assert "grammars" in p
    assert base["grammars"] == reverse["grammars"]
    assert reverse["groups"] == [g[::-1] for g in base["groups"]]
    assert alone["groups"] == [[item] for g in base["groups"] for item in g]


def main(root, first, reverse, alone):
    paths = [first, reverse, alone]
    verify([read(p / "plan.json") for p in paths])
    inputs = read(root / "sentences.json")
    rows = inputs["rows"]
    results = {
        k: s["predictions"](root, p, "binary")
        for k, p in zip(("first", "reverse", "alone"), paths, strict=True)
    }
    answers = {k: v["pred"] for k, v in results.items()}
    assert not any(None in seq for seq in answers.values())
    comparison = {}
    for key, (a, b) in {
        "order": ("first", "reverse"),
        "single": ("first", "alone"),
        "singleReverse": ("reverse", "alone"),
    }.items():
        diff = [i for i, (x, y) in enumerate(zip(answers[a], answers[b], strict=True)) if x != y]
        comparison[key] = dict(
            synthetic=sum("positive" in rows[i] for i in diff), total=len(diff), indices=diff
        )
        print(key, comparison[key]["synthetic"], len(diff))
    joint = [int(all(v)) for v in zip(*answers.values(), strict=True)]
    variants = {
        **answers,
        "unanimous": joint,
        "fields+alone": [
            int(s["screen"](x) and y) for x, y in zip(rows, answers["alone"], strict=True)
        ],
    }
    metrics = {k: s["report"](rows, v) for k, v in variants.items()}
    for k, m in metrics.items():
        print(k, round(results.get(k, {}).get("seconds", 0), 2), m)
    out = Path(mkdtemp(dir=root, prefix="order-"))
    s["pr"]["save"](
        out / "order.json",
        dict(
            schemaVersion=1,
            input=sha(root / "sentences.json"),
            results=results,
            comparison=comparison,
            metrics=metrics,
        ),
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
