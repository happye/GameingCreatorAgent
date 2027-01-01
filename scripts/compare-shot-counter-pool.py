"""Compare two observations per window with single-frame leftovers under a fixed global cap."""

import runpy
import sys
from pathlib import Path

p = runpy.run_path(str(Path(__file__).with_name("compare-shot-counter-priority.py")))
s = p["s"]


def redistribute(visible, original, start, mode):
    n = len(original)
    sizes = original.copy()
    order = sorted(range(n), key=lambda i: (i - start) % n)
    if mode == "span":
        order.sort(key=lambda i: -len(visible[i]))
    rank = {i: j for j, i in enumerate(order)}
    for i in order:
        if sizes[i] != 1 or len(visible[i]) < 2:
            continue
        # Pool solitary slots first. Only the broader policy may take from a larger window.
        donors = [j for j in order if rank[j] > rank[i] and sizes[j] == 1]
        if not donors and mode == "borrow":
            donors = [j for j in order if sizes[j] > 2]
        if donors:
            other = max(donors, key=lambda j: (sizes[j], rank[j]))
            sizes[other] -= 1
            sizes[i] += 1
    assert sum(sizes) == sum(original)
    return sizes


def evaluate(joint, raw, plan, truth, before, method, old=None):
    windows = []
    for case in plan["cases"]:
        section = [
            r for r in raw["rows"] if r["video"] == case["video"] and r["line"] == case["line"]
        ]
        windows.append([(r["index"], r["score"], r["y"]) for r in section if r["score"] >= 0.9])
    output = {}
    for mode in ("cycle", "span", "borrow"):
        results = []
        for start in range(len(windows)):
            attempts = []
            for offset in range(15):
                counts = [len(c["plans"][str(offset)][method]) for c in plan["cases"]]
                sizes = redistribute(windows, counts, (start + offset) % len(windows), mode)
                choices = [
                    s["sched"]["choose"](v, k, "edge") for v, k in zip(windows, sizes, strict=True)
                ]
                assert all(len(set(c)) == len(c) == k for c, k in zip(choices, sizes, strict=True))
                attempts.append(dict(initial=sum(counts), cap=0, extra=[], choices=choices))
            record = s["score"](joint, raw, plan, truth, before, attempts, method)
            record["totals"]["unseen"] = sum(not c for a in attempts for c in a["choices"])
            record["totals"]["short"] = sum(len(c) < 2 for a in attempts for c in a["choices"])
            results.append(record)
        output[mode] = results
        print(
            mode,
            *[
                (min(z), round(sum(z) / len(z), 1), max(z))
                for k in ("strict", "loss", "falsePositive", "unseen", "short")
                for z in [[x["totals"][k] for x in results]]
            ],
        )
    return output


if __name__ == "__main__":
    p["main"](*map(Path, sys.argv[1:]), evaluate=evaluate, label="pool")
