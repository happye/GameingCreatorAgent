"""V02 offline limited top-ups. Choose without expected values or knowing which windows are positive."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

split = runpy.run_path(str(Path(__file__).with_name("probe-shot-counter-split.py")))
s = split["s"]
read, sha = s["read"], s["sha"]
sched = split["sched"]


def proposal(visible, seen, policy):
    free = [i for i in visible if i not in seen]
    if not free or not seen:
        return None

    def spacing(i):
        return min(abs(i - j) for j in seen), visible[i]

    if policy == "gap":
        return 0, max(free, key=spacing)
    names = [i for i, r in seen.items() if r["name"]]
    values = [i for i, r in seen.items() if sched["s"]["classify"](r) == "ok"]
    if any(0 < b - a <= 45 for a in names for b in values):
        return None
    if values and not names:
        free = [i for i in free if any(0 < b - i <= 45 for b in values)]
    elif names and not values:
        free = [i for i in free if any(0 < i - a <= 45 for a in names)]
    if not free:
        return None
    return int(bool(names or values)), max(free, key=spacing)


def allocate(windows, policy, budget, fetch, start=0):
    extra = []
    while len(extra) < budget:
        choices = []
        for j, x in enumerate(windows):
            p = proposal(x["visible"], x["seen"], policy)
            if p:
                priority, i = p
                rank = {
                    "span": len(x["visible"]),
                    "quality": x["visible"][i],
                    "space": min(abs(i - k) for k in x["seen"]),
                }.get(policy, 0)
                choices.append((priority, -x["added"], rank, -((j - start) % len(windows)), j, i))
        if not choices:
            break
        _, _, _, _, j, index = max(choices)
        x = windows[j]
        x["seen"][index] = fetch(j, index)
        x["added"] += 1
        extra.append((j, index))
    return extra


def simulate(joint, raw, plan, method, policy, offset, ratio, start):
    windows = []
    sections = []
    hits = []

    def fetch(j, i):
        x = sections[j][i]
        return s["decide"](dict(x, name=i in hits[j]), {}, "phase")

    for j, (case, c) in enumerate(zip(plan["cases"], joint["results"]["single"], strict=True)):
        key = c["video"], c["line"]
        assert key == (case["video"], case["line"])
        part = [r for r in raw["rows"] if (r["video"], r["line"]) == key]
        sections.append(part)
        hits.append(set(c["names"]))
        seen = {i: fetch(j, i) for i in case["plans"][str(offset)][method]}
        windows.append(
            dict(
                visible={x["index"]: x["score"] for x in part if x["score"] >= 0.9},
                seen=seen,
                added=0,
            )
        )
    initial = sum(len(w["seen"]) for w in windows)
    cap = initial * ratio // 100
    picks = allocate(windows, policy, cap, fetch, start)
    assert sum(len(w["seen"]) for w in windows) == initial + len(picks) <= initial + cap
    return dict(initial=initial, cap=cap, extra=picks, choices=[sorted(w["seen"]) for w in windows])


def score(joint, raw, plan, truth, before, attempts, method):
    totals = dict(
        initial=0, extra=0, negativeCost=0, hit=0, strict=0, falsePositive=0, gain=0, loss=0, cap=0
    )
    windows = []
    for j, (case, c, ref) in enumerate(
        zip(plan["cases"], joint["results"]["single"], truth, strict=True)
    ):
        key = c["video"], c["line"]
        assert key == (ref["video"], ref["line"]) == (case["video"], case["line"])
        part = [x for x in raw["rows"] if (x["video"], x["line"]) == key]
        changes = []
        for offset, a in enumerate(attempts):
            dispute = []
            rows = []
            for i in a["choices"][j]:
                x = dict(part[i], name=i in c["names"])
                pair = s["read_line"](x)
                if (
                    not x["name"]
                    and pair
                    and any(
                        v and v != q for v, q in zip((x["left"], x["right"]), pair, strict=True)
                    )
                ):
                    dispute.append(i)
                rows.append(s["decide"](x, {}, "phase"))
            result = sched["details"](rows, tuple(ref["expected"]))
            old = before[method][j * 15 + offset]
            assert key == (old["video"], old["line"]) and int(old["offset"]) == offset
            strict = bool(result["clean"] and not dispute)
            if ref["hasPair"]:
                totals["hit"] += int(result["state"] == "correct")
                totals["strict"] += int(strict)
                totals["gain"] += int(strict and not old["strict"])
                totals["loss"] += int(old["strict"] and not strict)
            else:
                totals["falsePositive"] += int(result["state"] != "miss")
                totals["negativeCost"] += sum(n == j for n, _ in a["extra"])
            changes.append(dict(strict=strict, old=old["strict"], dispute=dispute, **result))
        windows.append(dict(video=key[0], line=key[1], target=ref["hasPair"], changes=changes))
    for a in attempts:
        totals["initial"] += a["initial"]
        totals["cap"] += a["cap"]
        totals["extra"] += len(a["extra"])
    return dict(totals=totals, windows=windows, attempts=attempts)


def main(folder, stress):
    plan = read(folder / "plan.json")
    previous = read(folder / "results.json")
    assert previous["plan"] == sha(folder / "plan.json")
    path = folder.parent.parent / "schedules-v3.json"
    assert previous["schedules"] == sha(path)
    fixed = read(path)["cases"]
    repair = [
        dict(
            video=k,
            line=i,
            hasPair=k == "merged",
            expected=["65", "66"] if k == "merged" and i == 31 else ["64", "65"],
        )
        for k in ("draft", "merged")
        for i in (16, 31)
    ]
    output = {}
    for block, root, truth in [("regular", folder.parent, fixed), ("repair", stress, repair)]:
        output[block] = {}
        joint = read(root / "joint.json")
        assert plan[block]["joint"] == sha(root / "joint.json")
        raw = read(root.parent / "readback.json")
        assert joint["readback"] == sha(root.parent / "readback.json")
        for method in ("grid", "inside", "edge", "split"):
            for policy in ("gap", "target"):
                records = []
                for start in range(len(truth)):
                    attempts = [
                        simulate(joint, raw, plan[block], method, policy, i, 10, start)
                        for i in range(15)
                    ]
                    records.append(
                        score(
                            joint,
                            raw,
                            plan[block],
                            truth,
                            previous[block]["phase"],
                            attempts,
                            method,
                        )
                    )
                output[block][method + "-" + policy] = records
                print(
                    block,
                    method,
                    policy,
                    *[
                        (min(a), round(sum(a) / len(a), 1), max(a))
                        for k in ("strict", "loss", "negativeCost", "falsePositive")
                        for a in [[x["totals"][k] for x in records]]
                    ],
                    flush=True,
                )
    out = Path(mkdtemp(dir=folder, prefix="topup-"))
    s["lib"]["save"](
        out / "replay.json",
        dict(schemaVersion=1, base=sha(folder / "results.json"), results=output),
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
