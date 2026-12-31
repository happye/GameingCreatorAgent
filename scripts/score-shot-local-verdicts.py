"""Compare visible digits, evidence/answer consistency and false confirmations per frame."""

import json
import re
import runpy
import sys
from collections import Counter
from pathlib import Path
from tempfile import mkdtemp

probe = runpy.run_path(str(Path(__file__).with_name("probe-shot-local-verdicts.py")))
s = probe["s"]
unique = runpy.run_path(str(Path(__file__).with_name("audit-shot-field-formats.py")))["unique"]


def verdict(value, claim):
    if value is None:
        return "看不清"
    return "可见" if value == claim else "相反"


def parse(raw, job):
    items = job["images"]
    try:
        rows = json.loads(
            re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw), object_pairs_hook=unique
        )
    except ValueError:
        return [None] * len(items)
    if (
        type(rows) is not list
        or len(rows) != len(items)
        or any(type(x) is not dict or x.get("id") != f"f{j}" for j, x in enumerate(rows))
    ):
        return [None] * len(items)
    out = []
    for row, item in zip(rows, items, strict=True):
        fields = {"id", "value"}
        if job["arm"] == "verify":
            fields.add("verdict")
        value = row.get("value")
        if (
            set(row) != fields
            or (value is not None and type(value) is not int)
            or ("verdict" in fields and row["verdict"] not in ("可见", "相反", "看不清"))
        ):
            out.append(None)
            continue
        observed = verdict(value, item["claim"])
        out.append(dict(value=value, observed=observed, answer=row.get("verdict", observed)))
    return out


def measure(items):
    c = Counter()
    for x in items:
        c["total"] += 1
        r = x["result"]
        if r is None:
            c["invalid"] += 1
            continue
        correct = r["value"] == x["truth"]
        answer = r["answer"] == x["expected"]
        c["exact"] += correct
        c["answer"] += answer
        c["computedAnswer"] += r["observed"] == x["expected"]
        c["computedFalse"] += r["observed"] == "可见" and x["expected"] != "可见"
        c["joint"] += correct and answer
        c["conflict"] += r["observed"] != r["answer"]
        c["falseConfirm"] += r["answer"] == "可见" and x["expected"] != "可见"
        c["falseAfterCheck"] += r["answer"] == r["observed"] == "可见" and x["expected"] != "可见"
        c["correctAfterCheck"] += correct and answer and r["observed"] == r["answer"]
        c["copiedWrong"] += r["value"] == x["claim"] and x["expected"] == "相反"
    return dict(c)


def score(root, hard, edge):
    plan = s["read"](root / "plan.json")
    digest = s["sha"](root / "plan.json")
    assert plan["jobs"] == probe["plan"](hard, edge)
    rounds = {}
    receipts = {}
    invalid = []
    seconds = Counter()
    for name, job in plan["jobs"].items():
        path = root / (name + ".json")
        x = s["read"](path)
        assert x["plan"] == digest and x["job"] == name
        receipts[name] = s["sha"](path)
        arm = job["arm"]
        seconds[arm] += x["seconds"]
        group = rounds.setdefault(name.split("-")[0], {}).setdefault(arm, {})
        rows = parse(x["raw"], job)
        if None in rows:
            invalid.append(name)
        for item, r in zip(job["images"], rows, strict=True):
            frame = str(item["frame"])
            assert frame not in group
            group[frame] = dict(
                result=r,
                truth=item["truth"],
                claim=item["claim"],
                expected=verdict(item["truth"], item["claim"]),
            )
    report = {}
    for arm in ("read", "verify"):
        tests = [rounds[str(j)][arm] for j in range(4)]
        assert all(
            Counter(v["expected"] for v in t.values()) == {"可见": 8, "相反": 8, "看不清": 8}
            for t in tests
        )
        regular = [v for t in tests[:3] for v in t.values()]
        metrics = [measure(t.values()) for t in tests]

        def changed(a, b):
            return [k for k, v in a.items() if b[k]["result"] != v["result"]]

        report[arm] = dict(
            perRound=metrics,
            regular=measure(regular),
            byClass={
                key: measure([v for v in regular if v["expected"] == key])
                for key in ("可见", "相反", "看不清")
            },
            orderChanged=changed(tests[0], tests[3]),
            seedChanged=sorted(
                set(changed(tests[0], tests[1]) + changed(tests[0], tests[2])), key=int
            ),
        )
        print(
            arm,
            report[arm]["regular"],
            [x.get("joint", 0) for x in metrics],
            report[arm]["orderChanged"],
            report[arm]["seedChanged"],
        )
    print("invalid", invalid, "seconds", seconds)
    out = Path(mkdtemp(dir=root, prefix="report-"))
    s["s"]["lib"]["save"](
        out / "verdicts.json",
        dict(
            schemaVersion=1,
            plan=digest,
            receipts=receipts,
            rounds=rounds,
            report=report,
            invalid=invalid,
            seconds=dict(seconds),
        ),
    )
    print(out)


if __name__ == "__main__":
    score(*map(Path, sys.argv[1:]))
