"""Compare referral accuracy and object evidence. No automatic clip approval."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

m = runpy.run_path(str(Path(__file__).with_name("score-shot-handoff-intent.py")))
s = m["s"]
# Literal requested object heads. An object match alone does not establish quantity or the action.
NAMED = (
    "饼",
    "面",
    "面包",
    "热汤",
    "包子",
    "橘子",
    "炒饭",
    "蛋糕",
    "烤串",
    "饭团",
    "三明治",
    "饺子",
)


def audit(root, models):
    base = s["read"](root / "routing.json")
    summary = {}
    common = None
    for folder, run in models:
        scores = s["read"](folder / "scores.json")
        spec = s["read"](run / "plan.json")
        assert scores["base"] == s["sha"](root / "routing.json") and scores["plan"] == s["sha"](
            run / "plan.json"
        )
        assert spec["inputs"] == base["inputs"]
        size = Path(spec["args"][spec["args"].index("-m") + 1]).parent.name
        seconds = 0
        for name, digest in scores["receipts"].items():
            assert s["sha"](run / name) == digest
            seconds += s["read"](run / name)["seconds"]
        assert len(scores["receipts"]) == len(spec["groups"]) == 12
        current = (spec["groups"], spec["template"])
        if common is None:
            common = current
        assert common == current
        inputs = []
        for j, rows in enumerate(scores["reports"]):
            assert len(rows) == 36
            for r, reference in zip(rows, base["reports"][j], strict=True):
                assert (r["text"], r["positive"]) == (reference["text"], reference["positive"])
            errors = [k for k, r in enumerate(rows) if r["pred"]["model"] != r["positive"]]
            false = [k for k, r in enumerate(rows) if not r["positive"] and r["pred"]["model"]]
            ungrounded = [
                k for k, r in enumerate(rows) if r["object"] and r["object"] not in r["text"]
            ]
            inputs.append(
                dict(metrics=m["metrics"](rows), errors=errors, false=false, ungrounded=ungrounded)
            )
        objects = []
        for k, (expected, row) in enumerate(zip(NAMED, scores["reports"][1][:12], strict=True)):
            assert expected in row["text"] and row["positive"]
            extracted = row["object"] or ""
            correct = bool(
                row["pred"]["model"] and expected in extracted and extracted in row["text"]
            )
            objects.append(dict(index=k, correct=correct, expected=expected, actual=extracted))
        print(
            size,
            round(seconds, 2),
            [x["metrics"]["model"] for x in inputs],
            sum(x["correct"] for x in objects),
            [x["ungrounded"] for x in inputs],
        )
        summary[size] = dict(
            inputs=inputs, objects=objects, seconds=seconds, scores=s["sha"](folder / "scores.json")
        )
    out = Path(mkdtemp(dir=root, prefix="summary-"))
    s["s"]["lib"]["save"](
        out / "summary.json",
        dict(schemaVersion=1, base=s["sha"](root / "routing.json"), summary=summary),
    )
    print(out)


if __name__ == "__main__":
    audit(Path(sys.argv[1]), zip(map(Path, sys.argv[2::2]), map(Path, sys.argv[3::2]), strict=True))
