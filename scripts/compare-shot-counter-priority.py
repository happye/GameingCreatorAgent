"""Replay tie-breaks on the fixed 16 windows and separately on 25 rendered cuts."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("replay-shot-counter-topup.py")))
read, sha = s["read"], s["sha"]


def ranking(joint, raw, plan, truth, before, method, old=None):
    result = {}
    for policy in ("target", "span", "quality", "space"):
        records = []
        for start in range(len(truth)):
            attempts = [
                s["simulate"](joint, raw, plan, method, policy, i, 10, start) for i in range(15)
            ]
            record = s["score"](joint, raw, plan, truth, before, attempts, method)
            if old and policy == "target":
                assert old[start]["totals"] == record["totals"]
            records.append(record)
        result[policy] = records
        print(
            policy,
            *[
                (min(a), round(sum(a) / len(a), 1), max(a))
                for k in ("strict", "negativeCost", "loss", "falsePositive")
                for a in [[r["totals"][k] for r in records]]
            ],
        )
    return result


def exported(variant, key, rows, evaluate=ranking):
    # Only evaluate pairs on non-mixed stretches. No frame crosses a boundary.
    cases = []
    plans = []
    data = []
    truth = []
    baseline = []
    for j, e in enumerate(variant["events"]):
        section = [
            dict(r, index=r["frame"] - e["lo"], line=j)
            for r in rows
            if e["lo"] <= r["frame"] < e["hi"]
        ]
        assert [x["index"] for x in section] == list(range(e["hi"] - e["lo"]))
        data.extend(section)
        names = [x["index"] for x in section if x["name"]]
        cases.append(dict(video=key, line=j, names=names))
        expected = e["expected"].split("从")[-1].split("变成")
        truth.append(dict(video=key, line=j, expected=expected, hasPair=True))
        visible = [(r["index"], r["score"], r["y"]) for r in section if r["score"] >= 0.9]
        options = {}
        for q in range(15):
            k = sum(i % 15 == q for i, _, _ in visible)
            selected = s["sched"]["choose"](visible, k, "edge")
            options[str(q)] = {"edge": selected}
            chosen = [section[i] for i in selected]
            merged = [s["s"]["decide"](r, {}, "phase") for r in chosen]
            d = s["sched"]["details"](merged, tuple(expected))
            conflict = False
            for x in chosen:
                pair = s["s"]["read_line"](x)
                if (
                    not x["name"]
                    and pair
                    and any(
                        a and a != b for a, b in zip((x["left"], x["right"]), pair, strict=True)
                    )
                ):
                    conflict = True
            baseline.append(dict(video=key, line=j, offset=q, strict=d["clean"] and not conflict))
        plans.append(dict(video=key, line=j, plans=options))
    print(key, "baseline", sum(x["strict"] for x in baseline))
    return evaluate(
        dict(results=dict(single=cases)),
        dict(rows=data),
        dict(cases=plans),
        truth,
        dict(edge=baseline),
        "edge",
    )


def main(top, stress, page, *folders, evaluate=ranking, label="priority"):
    folder = top.parent
    old = read(top / "replay.json")
    previous = read(folder / "results.json")
    plan = read(folder / "plan.json")
    assert old["base"] == sha(folder / "results.json") and previous["plan"] == sha(
        folder / "plan.json"
    )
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
        joint = read(root / "joint.json")
        assert plan[block]["joint"] == sha(root / "joint.json")
        raw = read(root.parent / "readback.json")
        assert joint["readback"] == sha(root.parent / "readback.json")
        print(block)
        output[block] = evaluate(
            joint,
            raw,
            plan[block],
            truth,
            previous[block]["phase"],
            "edge",
            old["results"][block]["edge-target"],
        )
    study = read(page / "review.json")
    assert study["readback"] == [sha(f / "readback.json") for f in folders]
    for f in folders:
        batch = read(f / "readback.json")
        for key, digest in batch["inputs"].items():
            v = study["variants"][key]
            assert digest == v["meta"]["sha"]
            output[key] = exported(
                v, key, [r for r in batch["rows"] if r["video"] == key], evaluate
            )
    out = Path(mkdtemp(dir=top, prefix=label + "-"))
    s["s"]["lib"]["save"](
        out / (label + ".json"),
        dict(
            schemaVersion=1,
            base=sha(top / "replay.json"),
            review=sha(page / "review.json"),
            results=output,
        ),
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
