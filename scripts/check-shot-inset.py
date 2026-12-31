"""Verify gameplay, held panel and audio independently at every presentation timestamp."""

import runpy
import sys
from itertools import groupby
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

m = runpy.run_path(str(Path(__file__).with_name("check-shot-spoken-damage.py")))
s = m["s"]


def run(out):
    r = s["read"](out / "inset.json")
    root = out.parent
    base = s["read"](root / "onset.json")
    assert (
        s["sha"](root / "onset.json") == r["parent"] and s["sha"](root / "onset.mp4") == base["sha"]
    )
    assert s["sha"](out / "inset.mp4") == r["sha"]
    images = {}
    for p in r["plans"]:
        path = out / f"{p['frame']}.png"
        assert s["sha"](path) == p["image"]
        with av.open(str(path)) as f:
            im = next(f.decode(video=0)).to_ndarray(format="rgb24").astype(float)
        for j in range(*p["interval"]):
            images[j] = im[:72] if j < p.get("reveal", p["interval"][0]) else im
    errors = []
    panels = []
    empty = []
    original = {}
    ids = []
    repeats = []
    marked = set()
    left, top = r["plans"][0].get("panelPosition", [32, 32])
    if "cut" in r["plans"][0]:
        for p in r["plans"]:
            ids.extend(p["frames"])
            frames = p["frames"]
            assert max(frames) < p["cut"]
            assert frames[p["comboStart"]] == p["frame"]
            if "replayStart" in p:
                boundary = p["replayStart"]
                assert boundary > p["comboStart"] and frames[boundary] < frames[0]
                for part in (frames[:boundary], frames[boundary:]):
                    assert part == list(range(part[0], p["cut"]))
                marked.update(range(len(ids) - len(frames) + boundary, len(ids)))
            else:
                assert all(b - a in (0, 1) for a, b in zip(frames, frames[1:], strict=False))
                assert frames[p["speechEnd"] - 1] <= p["lastMatching"]
            repeats.append(max(len(list(g)) for _, g in groupby(frames)))
        original = dict(s["frames"](root.parents[5], base["source"], set(ids), 1280, 720, None))
        print("max consecutive holds", repeats)
    with av.open(str(out / "inset.mp4")) as f, av.open(str(root / "onset.mp4")) as g:
        for j, (a, b) in enumerate(zip(f.decode(video=0), g.decode(video=0), strict=True)):
            assert a.pts * a.time_base == b.pts * b.time_base and a.pts * a.time_base * 30 == j
            x = a.to_ndarray(format="rgb24")
            y = original[ids[j]] if original else b.to_ndarray(format="rgb24")
            diff = np.abs(x[::4, ::4].astype(float) - y[::4, ::4])
            if marked:
                if j in marked:
                    assert np.abs(x[46:64, 1114:1116].astype(float) - [240, 191, 103]).mean() < 16
                else:
                    assert diff[8:19, 275:312].mean() < 12
            errors.append(float(diff[(top + 182) // 4 :].mean()))
            if j in images:
                height = len(images[j])
                pixels = x[top + 40 : top + 40 + height, left + 4 : left + 334]
                panels.append(float(np.abs(pixels - images[j]).mean()))
                if height == 72:
                    assert (
                        diff[
                            (top + 120) // 4 : (top + 168) // 4, (left + 8) // 4 : (left + 328) // 4
                        ].mean()
                        < 8
                    )
            else:
                empty.append(
                    float(diff[top // 4 : (top + 174) // 4, left // 4 : (left + 338) // 4].mean())
                )
    with av.open(str(out / "inset.mp4")) as f:
        audio = np.concatenate([x.to_ndarray().ravel() for x in f.decode(audio=0)])
    lag, score = m["w"]["correlate"](audio, m["w"]["pcm"](root / "voice.wav"))
    print(len(errors), max(errors), len(panels), max(panels), len(empty), max(empty), lag, score)
    assert (
        len(errors) == 270
        and len(panels) == sum(p["interval"][1] - p["interval"][0] for p in r["plans"])
        and max(panels) < 10
        and max(empty) < 8
        and max(errors) < 5
        and lag == 0
        and score > 0.99
    )
    folder = Path(mkdtemp(dir=out, prefix="check-"))
    s["s"]["lib"]["save"](
        folder / "check.json",
        dict(
            schemaVersion=1,
            parent=s["sha"](out / "inset.json"),
            background=errors,
            maxHolds=repeats,
            replayFrames=len(marked),
            panels=panels,
            withoutPanel=empty,
            lag=lag,
            correlation=float(score),
        ),
    )
    print(folder)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
