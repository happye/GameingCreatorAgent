"""Replay complete source timelines, scoring only after each schedule is fixed."""

import runpy
import sys
from bisect import bisect_left
from fractions import Fraction
from pathlib import Path
from tempfile import mkdtemp

import numpy as np

f = runpy.run_path(str(Path(__file__).with_name("freeze-shot-events.py")))
s = f["s"]
study = s["s"]["script"]("compare-shot-sampling")


def pulse(ts, images):
    # Colour excursions visible against both sides, at a 100 ms scale.
    a = np.stack([im.reshape(9, 8, 16, 8, 3).mean((1, 3), dtype=np.float32) for im in images])
    left = np.maximum(0, np.searchsorted(ts, np.array(ts) - 100000, side="right") - 1)
    right = np.minimum(len(ts) - 1, np.searchsorted(ts, np.array(ts) + 100000))
    d = np.minimum(abs(a - a[left]).mean(-1), abs(a - a[right]).mean(-1))
    return dict(zip(ts, (d.max((1, 2)) + d.mean((1, 2))).tolist(), strict=True))


def hits(ts, labels):
    return [
        i for i, x in enumerate(labels) if bisect_left(ts, x["start"]) < bisect_left(ts, x["end"])
    ]


def compare(root):
    samples = s["read"](root / "cores.json")["records"]
    assert samples.keys() == f["CORES"].keys()
    folder = root.parent
    out = Path(mkdtemp(dir=root, prefix="scores-"))
    result = {}
    for key, labels in samples.items():
        src = s["read"](folder / (key + ".json"))
        ts = src["times"]
        base = src["base"]
        duration = src["identity"]["duration"]
        clock = Fraction(src["identity"]["origin"])
        motion = study["scan"](
            dict(
                sourcePath=src["path"],
                sha256=key,
                originSeconds=dict(numerator=clock.numerator, denominator=clock.denominator),
                durationUs=duration,
            )
        )
        assert list(motion) == ts
        scores = pulse(
            ts, (im for _, im in s["frames"](folder, key, range(len(ts)), 128, 72, None))
        )
        assert [(x["start"], x["end"], x["label"]) for x in labels] == [
            (ts[i], ts[j + 1], name) for i, j, name in f["CORES"][key]
        ]
        group = result[key] = {}
        for mode in (
            "fixed",
            "cutGuard",
            "missingGuard",
            "motionGuard",
            "pulseGuard",
            "motion",
            "pulse",
        ):
            for extra in (0, round(len(base) / 10)):
                picked = study["allocate"](
                    base,
                    scores if mode.startswith("pulse") else motion,
                    src["edges"],
                    duration,
                    mode.replace("pulse", "motion"),
                    extra,
                )
                assert len(picked) == len(base) + extra
                group[mode + ("Plus" if extra else "")] = dict(
                    times=picked,
                    hits=hits(picked, labels),
                    **study["measure"](picked, duration, src["edges"]),
                )
        for name, priority in (("addPulse", scores), ("addMotion", motion)):
            extra = round(len(base) / 10)
            picked = base.copy()
            for t in sorted(ts, key=lambda t: -priority[t]):
                if min(abs(t - x) for x in picked) >= 100000:
                    picked.append(t)
                if len(picked) == len(base) + extra:
                    break
            picked.sort()
            assert len(picked) == len(base) + extra
            group[name] = dict(
                times=picked,
                hits=hits(picked, labels),
                **study["measure"](picked, duration, src["edges"]),
            )
        s["s"]["lib"]["save"](
            out / (key + ".json"),
            dict(
                schemaVersion=1,
                source=key,
                times=ts,
                pulse=list(scores.values()),
                motion=list(motion.values()),
            ),
        )
        print(key[:6], len(ts), flush=True)
    for mode in group:
        a = [g[mode] for g in result.values()]
        total = [len(x["hits"]) for x in a]
        dropped = sum(len(set(g["fixed"]["hits"]) - set(g[mode]["hits"])) for g in result.values())
        print(
            mode,
            sum(len(x["times"]) for x in a),
            total,
            sum(total),
            "lost",
            dropped,
            max(x["maxGap"] for x in a),
            np.sum([x["ordinary"] for x in a], axis=0),
        )
    s["s"]["lib"]["save"](
        out / "scores.json",
        dict(schemaVersion=1, cores=s["sha"](root / "cores.json"), records=result),
    )
    print(out)


if __name__ == "__main__":
    compare(Path(sys.argv[1]))
