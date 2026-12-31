"""Verify clip-to-source frame paths and readback during the measured spoken interval."""

import runpy
import sys
from fractions import Fraction
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

w = runpy.run_path(str(Path(__file__).with_name("retime-shot-fish.py")))
a = w["a"]
s = w["s"]
small = runpy.run_path(str(Path(__file__).with_name("review-shot-sync.py")))["small"]


def reference(src, start=47, stop=55):
    samples = {}
    with av.open(src["path"]) as c:
        stream = c.streams.video[0]
        origin = Fraction(src["identity"]["origin"])
        c.seek(int((origin + start) / stream.time_base), stream=stream)
        clock = {us: i for i, us in enumerate(src["times"])}
        for f in c.decode(video=0):
            us = int((f.pts * f.time_base - origin) * 1000000)
            if us > stop * 1_000_000:
                break
            if us >= start * 1_000_000:
                samples[clock[us]] = small(f)
    return np.array(list(samples)), np.stack(list(samples.values()))


def trace(path, ids, ref, offset=0, count=None):
    matched = []
    errors = []
    with av.open(str(path)) as c:
        for j, frame in enumerate(c.decode(video=0)):
            assert frame.pts * frame.time_base * 30 == j
            if j < offset:
                continue
            if count is not None and j >= offset + count:
                break
            x = small(frame)
            dist = np.abs(ref[:, ::3, ::3] - x[::3, ::3]).mean(axis=(1, 2))
            candidates = np.argpartition(dist, 8)[:8]
            diffs = np.abs(ref[candidates] - x).mean(axis=(1, 2))
            best = diffs.argmin()
            matched.append(int(ids[candidates[best]]))
            errors.append(float(diffs[best]))
    return matched, errors


def check(folder, transfer):
    d = w["checked"](folder / "sync.json")
    assert d["parent"] == s["sha"](folder.parent / "sync.json")
    key = d["media"]["60c"]["sha256"]
    source = transfer / (key + ".json")
    assert s["sha"](source) == d["sourceClock"]
    src = s["read"](source)
    assert s["sha"](Path(src["path"])) == key
    ids, ref = reference(src)
    v = d["voices"]["fish"]
    wav = a["JOBS"] / v["job"] / "result/narration.wav"
    assert s["sha"](wav) == v["sha"]
    pcm = a["pcm"](wav)[v["start"] : v["end"]]
    out = Path(mkdtemp(dir=folder, prefix="trace-"))
    print(out, flush=True)
    rows = {}
    fixed = "sourceSteps" in d["files"][0]["layout"][0]
    for root in (folder,) if fixed else (folder.parent, folder):
        data = w["checked"](root / "sync.json")
        assert data["voices"]["fish"] == v
        readings = w["checked"](root / "readability-4.json")
        for file in data["files"]:
            name = file["name"]
            if not name.startswith("fish-"):
                continue
            path = root / name
            counts = readings["results"][name]
            assert s["sha"](path) == file["sha"] == counts["sha"]
            frames, errors = trace(path, ids, ref)
            assert len(frames) == file["frames"] == 158
            seg = file["layout"][0]
            if "sourceSteps" in seg:
                expected = [seg["first"] + i for i in seg["sourceSteps"]]
                assert frames == expected, [
                    (j, a, b)
                    for j, (a, b) in enumerate(zip(frames, expected, strict=True))
                    if a != b
                ][:5]
            with av.open(str(path)) as c:
                samples = np.concatenate([x.to_ndarray().ravel() for x in c.decode(audio=0)])
            lag, corr = a["correlate"](samples, pcm)
            assert lag == 0 and corr > 0.99
            window = [
                j for j in range(len(frames)) if v["words"]["鲈鱼"] <= j / 30 < v["words"]["手感"]
            ]
            exact = [j for j in window if j in counts["fullFrames"]]
            longest = w["ocr"]["longest"](exact)
            ts = [src["times"][i] for i in frames]
            idx = min(range(len(ts)), key=lambda j: abs(ts[j] - 51046444))
            delta = round(1000 * (idx / 30 - v["words"]["鲈鱼"]))
            stages = [
                [j for j, i in enumerate(frames) if lo <= i <= hi]
                for lo, hi in [(2940, 3000), (3056, 3064), (3110, 3122)]
            ]
            cross = sum(t >= d["cut"] for t in ts)
            reverse = sum(x > y for x, y in zip(frames, frames[1:], strict=False))
            repeat = len(frames) - len(set(frames))
            print(
                name,
                frames[0],
                frames[-1],
                delta,
                cross,
                len(exact),
                len(window),
                longest,
                repeat,
                reverse,
                round(max(errors), 2),
                [len(x) for x in stages],
            )
            rows[name] = dict(
                sha=file["sha"],
                readback=s["sha"](root / "readability-4.json"),
                sourceFrames=frames,
                mae=errors,
                lag=lag,
                correlation=float(corr),
                window=window,
                exact=exact,
                longest=longest,
                deltaMs=delta,
                crossCut=cross,
                repeated=repeat,
                reversed=reverse,
                stages=stages,
            )
    s["s"]["lib"]["save"](
        out / "trace.json", dict(schemaVersion=1, parent=s["sha"](folder / "sync.json"), rows=rows)
    )


if __name__ == "__main__":
    check(*map(Path, sys.argv[1:]))
