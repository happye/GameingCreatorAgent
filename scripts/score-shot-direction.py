"""Check actual prompts, pixels, reverse direction and A/B label-swap stability."""

import runpy
import sys
from collections import Counter
from pathlib import Path
from tempfile import mkdtemp

m = runpy.run_path(str(Path(__file__).with_name("probe-shot-direction.py")))
s = m["s"]


def load(root, file):
    path = root / file
    p = s["read"](path)
    digest = s["sha"](path)
    receipts = {}
    for name, job in p["jobs"].items():
        for f in job["names"]:
            assert job["images"][f] == s["sha"](root / f)
        dst = root / (name + ".json")
        r = s["read"](dst)
        assert r["job"] == name and r["plan"] == digest
        job.update(actual=r["raw"], seconds=r["seconds"])
        receipts[name] = s["sha"](dst)
    return p, receipts


def score(root, visible=False):
    data, multi = load(root, "plan.json")
    label = "visible" if visible else "endpoints"
    solo, single = load(root, label + ".json")
    assert solo["base"] == s["sha"](root / "plan.json") and solo["identity"] == data["identity"]
    groups = {}
    for mode in ("separate", "strip"):
        entries = {}
        counts = Counter()
        for idx, (ids, a, b, expected) in enumerate(m["CASES"]):
            group = [data["jobs"][f"{idx}-{order}-{mode}"] for order in m["ORDERS"]]
            answers = []
            for j, job in enumerate(group):
                assert job["expected"] == (expected, expected[::-1], "U")[j]
                assert job["ids"] == list((ids, ids[::-1], (ids[1],) * 3)[j])
                assert f"A：{a}。\nB：{b}。" in job["prompt"]
                actual = job["actual"]
                answers.append(actual)
                counts["invalid"] += actual not in ("AB", "BA", "U")
                counts["seconds"] += job["seconds"]
                counts[m["ORDERS"][j]] += actual == job["expected"]
            counts["both"] += answers[:2] == [expected, expected[::-1]]
            counts["all"] += answers == [expected, expected[::-1], "U"]
            counts["sameDirection"] += answers[0] == answers[1] and answers[0] in ("AB", "BA")
            entries[idx] = answers
        groups[mode] = dict(counts=dict(counts), answers=entries)
        print(mode, dict(counts))
    counts = Counter()
    entries = {}
    for idx, (_, _, _, expected) in enumerate(m["CASES"]):
        pair = []
        for swap in (0, 1):
            ends = []
            for j in (0, 1):
                prefix = "visible-" if visible else ""
                job = solo["jobs"][f"{prefix}single-{idx}-{swap}-{j}"]
                assert job["expected"] == (expected[::-1] if swap else expected)[j]
                assert job["names"] == [data["jobs"][f"{idx}-forward-separate"]["names"][2 * j]]
                value = job["actual"]
                counts["invalid"] += value not in ("A", "B", "U")
                counts["seconds"] += job["seconds"]
                counts["correctEndpoint"] += value == job["expected"]
                if value not in ("A", "B"):
                    value = "U"
                elif swap:
                    value = {"A": "B", "B": "A"}[value]
                ends.append(value)
            outcome = "".join(ends)
            pair.append(outcome)
            counts["swapped" if swap else "original"] += outcome == expected
        accepted = pair[0] == pair[1] and pair[0] in ("AB", "BA")
        counts["accepted"] += accepted
        counts["stableCorrect"] += accepted and pair[0] == expected
        counts["stableWrong"] += accepted and pair[0] != expected
        entries[idx] = pair
    print(label, dict(counts), entries)
    groups[label] = dict(counts=dict(counts), answers=entries)
    out = Path(mkdtemp(dir=root, prefix="report-"))
    s["s"]["lib"]["save"](
        out / "directions.json",
        dict(
            schemaVersion=1,
            plan=solo["base"],
            single=s["sha"](root / (label + ".json")),
            receipts={**multi, **single},
            groups=groups,
        ),
    )
    print(out)


if __name__ == "__main__":
    score(Path(sys.argv[1]), "--visible" in sys.argv)
