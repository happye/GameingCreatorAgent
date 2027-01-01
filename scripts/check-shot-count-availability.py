"""Change candidate availability while keeping all prompt decisions fixed, using actual Studio code."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("replay-shot-spoken-count.py")))
read, sha = s["read"], s["sha"]


def scenarios(source):
    timeline = source["view"]["timeline"]
    orders = sorted({x["observableFacts"][0].split("变成")[-1] for x in timeline})
    assert orders == ["65", "66"]
    for key in ("prefer66", "only65", "only66"):
        events = (
            sorted(timeline, key=lambda x: x["observableFacts"][0], reverse=True)
            if key == "prefer66"
            else [x for x in timeline if x["observableFacts"][0].endswith(key[-2:])]
        )
        yield key, dict(source, view=dict(source["view"], timeline=events))


def evaluate(labels, ordinary, groups):
    output = {}
    for arm in ordinary[0]:
        report = dict(
            robust=0,
            flips=0,
            absentRejected=0,
            absentWrong=0,
            missingTarget=0,
            negativeAny=0,
            decisionHit=0,
            negative=0,
            positive=0,
        )
        for i, y in enumerate(labels):
            initial = ordinary[i][arm]
            variants = {k: v[i][arm]["value"] for k, v in groups.items()}
            if y == "no":
                report["negative"] += 1
                report["negativeAny"] += int(bool(initial["value"] or any(variants.values())))
                continue
            report["positive"] += 1
            report["decisionHit"] += int(initial["decision"] == y)
            if y == "any":
                report["robust"] += int(bool(initial["value"] and all(variants.values())))
                continue
            report["flips"] += int(initial["value"] != variants["prefer66"])
            report["missingTarget"] += int(initial["decision"] == "any")
            absent = variants["only65" if y == "66" else "only66"]
            report["absentRejected"] += int(not absent)
            report["absentWrong"] += int(bool(absent))
            report["robust"] += int(
                not absent and initial["value"] == variants["prefer66"] == variants["only" + y] == y
            )
        output[arm] = report
    return output


def main(folder):
    root = folder.parent
    result = read(folder / "result.json")
    inputs = read(root / "sentences.json")
    assert result["input"] == sha(root / "sentences.json") and inputs["source"] == sha(
        root.parent / "study.json"
    )
    study = read(root.parent / "study.json")
    requests = [
        dict(text=text, arms={k: t["decision"] for k, t in record.items()})
        for text, record in zip(inputs["texts"], result["results"], strict=True)
    ]
    out = Path(mkdtemp(dir=folder, prefix="availability-"))
    print(out, flush=True)
    groups = {}
    for key, source in scenarios(study["source"]):
        groups[key] = s["r"]["replay"](root.parent, dict(study, source=source), s["JS"], requests)
        print(key, len(groups[key]), flush=True)
    assert result["labels"] == sha(root / "labels.json")
    metrics = evaluate(read(root / "labels.json")["labels"], result["results"], groups)
    for k, v in metrics.items():
        print(k, v["robust"], v["absentWrong"], v["negativeAny"], v["decisionHit"])
    s["s"]["lib"]["save"](
        out / "availability.json",
        dict(schemaVersion=1, input=sha(folder / "result.json"), groups=groups, metrics=metrics),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
