"""V02. Recheck the calibration result against grid offsets and endpoint uncertainty."""

import runpy
import sys
from bisect import bisect_left
from pathlib import Path
from tempfile import mkdtemp

c = runpy.run_path(str(Path(__file__).with_name("compare-shot-events.py")))
s = c["s"]
read, sha = s["read"], s["sha"]


def phase_grid(base, ts, offset):
    # Keep the same source bins, including a possible partial last bin.
    out = []
    for t in base:
        i = bisect_left(ts, t + offset)
        end = bisect_left(ts, (t // 500000 + 1) * 500000)
        out.append(ts[min(i, end - 1)])
    return out


def run(root):
    samples = read(root.parent / "cores.json")["records"]
    frozen = read(root / "scores.json")
    assert frozen["cores"] == sha(root.parent / "cores.json")
    out = Path(mkdtemp(dir=root, prefix="phases-"))
    records = {}
    for key, labels in samples.items():
        src = read(root.parent.parent / (key + ".json"))
        score = read(root / (key + ".json"))
        ts = src["times"]
        assert score["times"] == ts and score["source"] == key
        duration = src["identity"]["duration"]
        group = records[key] = {}
        for ms in range(0, 500, 100):
            base = phase_grid(src["base"], ts, ms * 1000)
            for mode in ("fixed", "motionGuard", "pulseGuard"):
                vals = dict(
                    zip(ts, score["pulse" if mode == "pulseGuard" else "motion"], strict=True)
                )
                sel = c["study"]["allocate"](
                    base, vals, src["edges"], duration, mode.replace("pulse", "motion")
                )
                quality = c["study"]["measure"](sel, duration, src["edges"])
                assert quality["ordinary"][0] == quality["ordinary"][1] and len(sel) == len(
                    src["base"]
                )
                if ms == 0:
                    assert sel == frozen["records"][key][mode]["times"]
                counts = {}
                for shift in [-1, 0, 1]:
                    regions = [
                        dict(start=ts[x["first"] - shift], end=ts[x["last"] + 1 + shift])
                        for x in labels
                    ]
                    counts[str(shift)] = c["hits"](sel, regions)
                group.setdefault(mode, []).append(
                    dict(times=sel, counts=counts, offsetMs=ms, **quality)
                )
    for mode in group:
        for d in ("-1", "0", "1"):
            print(
                mode,
                d,
                [sum(len(a[mode][i]["counts"][d]) for a in records.values()) for i in range(5)],
            )
    s["s"]["lib"]["save"](
        out / "phases.json",
        dict(schemaVersion=1, parent=sha(root / "scores.json"), records=records),
    )
    print(out)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
