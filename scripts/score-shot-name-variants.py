"""Compare strict name recognition on the frozen frame lists. Reuse only the counter observations."""

import runpy
import sys
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("score-shot-schedules.py")))
t = s["t"]
lib = s["lib"]
verified = t["verified"]
exact = t["score"]["exact_name"]
LABELS = dict(
    base="图标及文字", wide="保留首字", white="反色白边", border="外扩黑边", contrast="全行增强"
)


def compute(folder):
    original = verified(folder.parent / "readback.json")
    base = [r for r in original["rows"] if r["ocr"]]
    summary = {}
    for key in LABELS:
        if key == "base":
            summary[key] = [r["name"] for r in base]
            continue
        result = verified(folder / (key + ".json"))
        assert result["readback"] == lib["sha"](folder.parent / "readback.json")
        hits = []
        for row, record, reading in zip(base, result["rows"], result["readings"], strict=True):
            assert all(row[k] == record[k] for k in ("line", "index", "video", "frame"))
            assert lib["sha"](folder.parent / record["image"]) == record["parent"]
            assert lib["sha"](folder / key / record["image"]) == reading["sha"]
            hits.append(any(exact(x) for x in reading["lines"]))
        summary[key] = hits
    return base, summary


def temporal(root, base, key):
    data = verified(root / (key + ".json"))
    assert data["input"] == lib["sha"](root.parent / "readback.json")

    def ident(r):
        return tuple(r[k] for k in ("video", "line", "frame", "index"))

    by_id = {}
    for i, r in enumerate(data["rows"]):
        assert lib["sha"](root / key / f"{i:04d}.jpg") == r["sha"]
        assert r["name"] == any(exact(x) for x in r["lines"])
        assert ident(r) not in by_id
        by_id[ident(r)] = r["name"]
    assert len(by_id) == len(base)
    return [by_id.pop(ident(r)) for r in base]


def main(windows, stress, temporal_win, temporal_stress):
    cases = verified(windows.parent / "schedules-v3.json")["cases"]
    for root in (windows, stress):
        base, summary = compute(root)
        other = temporal_stress if root == stress else temporal_win
        assert other.parent == root.parent
        for key in ("single", "aligned"):
            summary[key] = temporal(other, base, key)
        if root == stress:
            cases = [
                dict(
                    video=k,
                    line=i,
                    hasPair=k == "merged",
                    expected=["65", "66"] if k == "merged" and i == 31 else ["64", "65"],
                )
                for k in ("draft", "merged")
                for i in (16, 31)
            ]
        details = {}
        for key, hits in summary.items():
            results = []
            for c in cases:
                rows = [
                    dict(r, name=hit)
                    for r, hit in zip(base, hits, strict=True)
                    if (r["video"], r["line"]) == (c["video"], c["line"])
                ]
                expected = tuple(c["expected"])
                phases = [
                    s["details"]([r for r in rows if r["index"] % 15 == i], expected)
                    for i in range(15)
                ]
                results.append(
                    dict(
                        line=c["line"],
                        video=c["video"],
                        target=c["hasPair"],
                        names=[r["index"] for r in rows if r["name"]],
                        dense=s["details"](rows, expected),
                        paired=sum(p["state"] == "correct" for p in phases),
                        clean=sum(p["clean"] for p in phases),
                    )
                )
            details[key] = results
            print(
                root.name,
                key,
                sum(hits),
                sum(r["paired"] for r in results if r["target"]),
                sum(r["paired"] for r in results if not r["target"]),
                [r["paired"] for r in results],
                flush=True,
            )
        lib["save"](
            root / "joint.json",
            dict(
                schemaVersion=1,
                temporal=other.name,
                inputs={
                    k: lib["sha"]((root if k in LABELS else other) / (k + ".json"))
                    for k in summary
                    if k != "base"
                },
                readback=lib["sha"](root.parent / "readback.json"),
                results=details,
            ),
        )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
