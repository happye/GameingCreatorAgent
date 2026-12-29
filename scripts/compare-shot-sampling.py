"""V02. Evaluate actual decoded timestamps without exporting or sending frames."""

import hashlib
import json
from bisect import bisect_left
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

W = Path(".cache/scratch/shot95")
BUDGET = {"005ca06": 130, "78cb4df": 913, "8fe5041": 428, "aa2e576": 117}


def scan(media):
    path = Path(media["sourcePath"])
    with path.open("rb") as f:
        assert hashlib.file_digest(f, "sha256").hexdigest() == media["sha256"]
    origin = Fraction(**media["originSeconds"])
    prev = None
    scores = {}
    with av.open(str(path)) as video:
        video.streams.video[0].thread_type = "AUTO"
        for frame in video.decode(video=0):
            t = int((frame.pts * frame.time_base - origin) * 1000000)
            if not 0 <= t < media["durationUs"]:
                continue
            plane = frame.planes[0]
            assert frame.format.name in ("yuv420p", "yuvj420p", "nv12")
            y = np.ndarray((frame.height, plane.line_size), np.uint8, buffer=plane)
            a = y[:: max(1, frame.height // 108), : frame.width : max(1, frame.width // 192)][
                :108, :192
            ].astype(np.int16)
            # Change in local edges responds to small high-contrast strokes.
            edges = np.abs(np.diff(a, axis=1, prepend=a[:, :1]))
            score = 0.0
            if prev is not None:
                diff = np.abs(a - prev[0]) + np.abs(edges - prev[1])
                tiles = diff.reshape(9, 12, 12, 16).mean(axis=(1, 3))
                score = float(tiles.max() + tiles.mean())
            scores[t] = round(score, 3)
            prev = a, edges
    return scores


def allocate(base, scores, edges, duration, mode, extra=0):
    times = sorted(scores)
    assert set(base) <= set(times)
    choices = base.copy()
    priority = {t: 0.0 for t in times}
    if mode.startswith("motion"):
        priority = scores
    if mode == "missingGuard":
        # Only move into a shot if the original schedule skipped it altogether.
        for a, b in zip([0, *edges], [*edges, duration], strict=True):
            if bisect_left(base, a) == bisect_left(base, b):
                for t in times[bisect_left(times, a) : bisect_left(times, b)]:
                    priority[t] = 1 / (1 + abs(t - (a + b) / 2))
    if mode.startswith("cut"):
        for edge in edges:
            i = bisect_left(times, edge)
            if i < len(times):
                priority[times[i]] = 1.0
    for i, t in enumerate(base):
        if mode == "fixed":
            break
        lo = max(t - 200000, (base[i + 1] if i + 1 < len(base) else duration) - 750000)
        hi = min(t + 200000, (choices[i - 1] if i else 0) + 750000)
        if mode.endswith("Guard"):
            lo = max(lo, t // 500000 * 500000)
            hi = min(hi, (t // 500000 + 1) * 500000 - 1)
        choices[i] = max(
            times[bisect_left(times, lo) : bisect_left(times, hi + 1)],
            key=lambda x: (priority[x], -abs(x - t)),
        )
    for t in sorted(times, key=lambda t: -priority[t]):
        if not extra or not priority[t]:
            break
        i = bisect_left(choices, t)
        if (not i or t - choices[i - 1] >= 100000) and (
            i == len(choices) or choices[i] - t >= 100000
        ):
            choices.insert(i, t)
            extra -= 1
    # Fill remaining slots at the widest gaps, including the ends.
    while extra:
        a, b = max(zip([0, *choices], [*choices, duration], strict=True), key=lambda p: p[1] - p[0])
        t = times[bisect_left(times, (a + b) // 2)]
        assert a < t < b
        choices.insert(bisect_left(choices, t), t)
        extra -= 1
    return choices


def measure(ts, duration, edges):
    gaps = [b - a for a, b in zip([0, *ts], [*ts, duration], strict=True)]
    assert min(gaps) >= 0 and max(gaps) <= 750000 and len(set(ts)) == len(ts)

    def count(intervals):
        return [sum(bisect_left(ts, a) < bisect_left(ts, b) for a, b in intervals), len(intervals)]

    return dict(
        maxGap=max(gaps),
        short=count(
            [
                (a, b)
                for a, b in zip([0, *edges], [*edges, duration], strict=True)
                if 0 < b - a <= 500000
            ]
        ),
        ordinary=count([(a, a + 500000) for a in range(0, duration - 499999, 500000)]),
    )


def main():
    cuts = json.loads((W.parent / "observations/cuts.json").read_bytes())
    results = {}
    for k, n in BUDGET.items():
        record = cuts[k]
        mf = Path(record["manifest"])
        data = json.loads(mf.read_bytes())
        media = data["media"]
        base = [x["sourceUs"] for x in data["images"]]
        assert len(base) == n
        edges = record["edges"]
        scores = scan(media)
        print(k, len(scores), len(set(base) - scores.keys()), flush=True)
        variants = {}
        for mode in ("fixed", "cut", "motion", "cutGuard", "motionGuard", "missingGuard"):
            for extra in (0, round(n / 10)):
                ts = allocate(base, scores, edges, media["durationUs"], mode, extra)
                assert len(ts) == n + extra
                variants[mode + ("Plus" if extra else "")] = dict(
                    times=ts, **measure(ts, media["durationUs"], edges)
                )
        results[k] = dict(
            source=media["sha256"],
            manifest=hashlib.sha256(mf.read_bytes()).hexdigest(),
            edges=edges,
            variants=variants,
        )
    raw = json.dumps(dict(version=1, results=results)).encode()
    (W / "v02.json").write_bytes(raw)
    (W / "v02.json.sha256").write_text(hashlib.sha256(raw).hexdigest(), encoding="ascii")
    for m in variants:
        group = [x["variants"][m] for x in results.values()]
        print(
            m,
            sum(len(x["times"]) for x in group),
            max(x["maxGap"] for x in group),
            *[np.sum([x[key] for x in group], axis=0) for key in ("short", "ordinary")],
        )


if __name__ == "__main__":
    main()
