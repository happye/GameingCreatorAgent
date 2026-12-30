"""Equal-budget replay. Feedback sees only OCR it has requested."""

import runpy
import sys
from collections import Counter
from pathlib import Path

import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("review-shot-pickup-repairs.py")))
t = s["t"]
lib = t["lib"]
METHODS = {
    "grid": "固定间隔",
    "inside": "图标内均分",
    "edge": "从两端向内",
    "score": "分段取最高匹配",
    "change": "界面变化优先",
    "feedback": "缺什么再读什么",
}


def choose(visible, k, method):
    if k <= 0:
        return []
    if len(visible) <= k:
        return [v[0] for v in visible]
    if method == "inside":
        return [visible[int((j + 0.5) * len(visible) / k)][0] for j in range(k)]
    if method == "edge":
        margin = min((len(visible) - k) / 2, 0.1 * (len(visible) - 1))
        return [visible[int(x)][0] for x in np.linspace(margin, len(visible) - 1 - margin, k)]
    if method == "score":
        return [
            max(visible[len(visible) * j // k : len(visible) * (j + 1) // k], key=lambda x: x[1])[0]
            for j in range(k)
        ]
    if method != "change":
        raise ValueError(method)
    # Prefer the first stable group after the icon appears or moves. Then cover the longest gap.
    groups = []
    for x in visible:
        if not groups or x[0] > groups[-1][-1][0] + 1 or abs(x[2] - groups[-1][-1][2]) > 5:
            groups.append([])
        groups[-1].append(x)
    candidates = [g[min(len(g) - 1, 5)][0] for g in groups if len(g) >= 4]
    points = {v[0] for v in visible}
    selected = candidates[:k]
    if not selected:
        selected = [visible[0][0]]
    while len(selected) < k:
        selected.append(
            max(sorted(points - set(selected)), key=lambda x: min(abs(x - y) for y in selected))
        )
    return sorted(selected)


def details(rows, expected):
    found = set()
    for i, r in enumerate(rows):
        if s["classify"](r) != "ok":
            continue
        if any(p["name"] and 0 < r["frame"] - p["frame"] <= 45 for p in rows[:i]):
            found.add((r["left"], r["right"]))
    bad = sum(s["classify"](r) == "conflict" for r in rows)
    return dict(
        state="miss" if not found else "correct" if found == {expected} else "conflict",
        anyCorrect=expected in found,
        badReadings=bad,
        clean=found == {expected} and not bad,
    )


def outcome(rows, expected):
    return details(rows, expected)["state"]


def feedback(visible, k, offset, step, read):
    # Start at a regular sample. Look before counts or after the name.
    # Choose high-scoring frames in new time regions, never inspect unread OCR.
    scores = {x[0]: x[1] for x in visible}
    seen = {}
    if not k:
        return []
    first = next(i for i in scores if i % step == offset)
    seen[first] = read(first)
    while len(seen) < k:
        names = [i for i, r in seen.items() if r["name"]]
        counts = [i for i, r in seen.items() if s["classify"](r) == "ok"]
        pool = sorted(scores.keys() - seen.keys())
        if names and not counts:
            choices = [i for i in pool if 4 <= i - min(names) <= 45]
        elif counts and not names:
            choices = [i for i in pool if 4 <= max(counts) - i <= 45]
        else:
            choices = []

        def utility(i):
            spacing = min(abs(i - j) for j in seen)
            return min(step, spacing) / step + scores[i], spacing

        nxt = max(choices or pool, key=utility)
        seen[nxt] = read(nxt)
    return sorted(seen)


def compare(rows, expected):
    visible = [(i, r["score"], r["y"]) for i, r in enumerate(rows) if r["score"] >= 0.90]
    totals = {}
    for step in (15, 6, 3):
        stats = {}
        for method in METHODS:
            phases = []
            for offset in range(step):
                fixed = [v[0] for v in visible if v[0] % step == offset]
                chosen = (
                    fixed
                    if method == "grid"
                    else feedback(visible, len(fixed), offset, step, rows.__getitem__)
                    if method == "feedback"
                    else choose(visible, len(fixed), method)
                )
                assert len(fixed) == len(chosen) == len(set(chosen))
                phases.append(dict(chosen=chosen, **details([rows[i] for i in chosen], expected)))
            stats[method] = dict(
                counts=Counter(p["state"] for p in phases),
                phases=phases,
                budget=sum(len(p["chosen"]) for p in phases),
            )
        totals[step] = stats
    return totals


def main(folder):
    study = s["verified"](folder / "scope.json")
    assert s["sha"](folder / "readback.json") == study["readback"]
    data = s["verified"](folder / "readback.json")
    output = []
    for c in study["cases"]:
        rows = [r for r in data["rows"] if (r["video"], r["line"]) == (c["video"], c["line"])]
        assert [r["frame"] for r in rows] == list(range(c["start"], c["end"]))
        expected = ("65", "66") if c["anchor"] in (56, 59) else ("64", "65")
        # Truncated #1 contains the last pickup label and first counter, unlike the other partial controls.
        has_pair = c["complete"] or (c["video"] == "draft" and c["line"] == 1)
        output.append(
            dict(
                **c,
                hasPair=has_pair,
                expected=expected,
                dense=outcome(rows, expected),
                denseDetails=details(rows, expected),
                results=compare(rows, expected),
            )
        )
        print(
            c["video"],
            c["line"],
            output[-1]["dense"],
            [v["counts"].get("correct", 0) for v in output[-1]["results"][15].values()],
        )
    for step in (15, 6, 3):
        for method in METHODS:
            relevant = [x["results"][step][method] for x in output if x["hasPair"]]
            print(
                step,
                method,
                sum(v["budget"] for v in relevant),
                sum((v["counts"] for v in relevant), Counter()),
            )
    lib["save"](
        folder / "schedules-v3.json",
        dict(schemaVersion=1, scope=s["sha"](folder / "scope.json"), cases=output),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
