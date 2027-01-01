"""Reuse frozen name detections at each fixed sampling offset and change only counter decoding."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("score-shot-number-fields.py")))
details = runpy.run_path(str(Path(__file__).with_name("score-shot-schedules.py")))["details"]
read, sha = s["read"], s["sha"]


def compare(root, cases):
    joint = read(root / "joint.json")
    assert joint["readback"] == sha(root.parent / "readback.json")
    rows = read(root.parent / "readback.json")["rows"]
    result = {}
    for name, stored in joint["results"].items():
        stats = {}
        for mode in ["original", "line", "phase"]:
            items = []
            for c, base in zip(cases, stored, strict=True):
                assert (c["video"], c["line"], c["hasPair"]) == (
                    base["video"],
                    base["line"],
                    base["target"],
                )
                section = []
                conflicts = []
                for r in rows:
                    if not r["ocr"] or (r["video"], r["line"]) != (c["video"], c["line"]):
                        continue
                    row = dict(r, name=r["index"] in base["names"])
                    pair = s["read_line"](row)
                    if (
                        not row["name"]
                        and pair
                        and any(
                            x and x != y
                            for x, y in zip((row["left"], row["right"]), pair, strict=True)
                        )
                    ):
                        conflicts.append(row["index"])
                    section.append(s["decide"](row, {}, mode))
                phases = [
                    details([r for r in section if r["index"] % 15 == offset], tuple(c["expected"]))
                    for offset in range(15)
                ]
                if mode == "original":
                    assert sum(p["state"] == "correct" for p in phases) == base["paired"]
                    assert sum(p["clean"] for p in phases) == base["clean"]
                for j, p in enumerate(phases):
                    disputed = [x for x in conflicts if x % 15 == j]
                    items.append(
                        dict(
                            line=c["line"],
                            video=c["video"],
                            phase=j,
                            target=c["hasPair"],
                            disputed=disputed,
                            strictClean=p["clean"] and not disputed,
                            **p,
                        )
                    )
            stats[mode] = items
        result[name] = stats
        print(root.name, name, end=" ")
        for mode, items in stats.items():
            good = {i for i, t in enumerate(items) if t["target"] and t["state"] == "correct"}
            if mode == "original":
                initial = good
            print(
                (
                    len(good),
                    sum(t["clean"] for t in items if t["target"]),
                    sum(t["state"] != "miss" for t in items if not t["target"]),
                    len(good - initial),
                    len(initial - good),
                    sum(t["strictClean"] for t in items if t["target"]),
                ),
                end=" ",
            )
        print()
    return dict(joint=sha(root / "joint.json"), results=result)


def main(regular, repair):
    path = regular.parent / "schedules-v3.json"
    fixed = read(path)["cases"]
    stress = [
        dict(
            video=k,
            line=i,
            hasPair=k == "merged",
            expected=["65", "66"] if k == "merged" and i == 31 else ["64", "65"],
        )
        for k in ("draft", "merged")
        for i in (16, 31)
    ]
    data = dict(
        schemaVersion=1,
        schedules=sha(path),
        regular=compare(regular, fixed),
        repair=compare(repair, stress),
    )
    out = Path(mkdtemp(dir=regular, prefix="fields-"))
    s["lib"]["save"](out / "results.json", data)
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
