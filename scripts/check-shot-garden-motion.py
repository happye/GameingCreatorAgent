"""Match actual mixed-source MP4 frames to the two independent source clocks."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

m = runpy.run_path(str(Path(__file__).with_name("check-shot-fish-motion.py")))
w = m["w"]
a = w["a"]
s = w["s"]


def check(root, transfer):
    d = w["checked"](root / "sync.json")
    assert d["parent"] == s["sha"](root.parent / "sync.json")
    originals = {}
    serving = any(row["term"] == "招待" for f in d["files"] for row in f["layout"])
    for key, bounds in [("60c", (62, 66)), ("36f", (3, 9))]:
        sha = d["media"][key]["sha256"]
        src = transfer / (sha + ".json")
        assert s["sha"](src) == d["clocks"][key]
        meta = s["read"](src)
        assert s["sha"](Path(meta["path"])) == sha
        originals[key] = (meta["times"], *m["reference"](meta, *bounds))
        if serving and key == "60c":
            originals["招待"] = (meta["times"], *m["reference"](meta, 89, 91))
    v = d["voices"]["garden"]
    path = a["JOBS"] / v["job"] / "result/narration.wav"
    assert s["sha"](path) == v["sha"]
    voice = a["pcm"](path)[v["start"] : v["end"]]
    report = {}
    for folder in (root,) if serving else (root.parent, root):
        study = w["checked"](folder / "sync.json")
        for file in study["files"]:
            if not file["name"].startswith("garden-"):
                continue
            path = folder / file["name"]
            assert s["sha"](path) == file["sha"]
            with av.open(str(path)) as media:
                audio = np.concatenate([f.to_ndarray().ravel() for f in media.decode(audio=0)])
            lag, corr = a["correlate"](audio, voice)
            assert lag == 0 and corr > 0.99
            segments = []
            for row in file["layout"]:
                ts, ids, ref = originals[row["term"] if row["term"] == "招待" else row["run"]]
                frames, mae = m["trace"](path, ids, ref, row["offset"], row["count"])
                assert len(frames) == row["count"]
                start, stop = row["sourceEvent"]
                lo = ts.index(round(start * 1e6))
                hi = ts.index(round(stop * 1e6) - 1)
                target = ts.index(round(row["anchor"] * 1e6))
                j = min(range(len(frames)), key=lambda j: abs(frames[j] - target))
                delta = round(1000 * ((row["offset"] + j) / 30 - row["word"]))
                disputed = []
                if "sourceSteps" in row:
                    expected = [row["first"] + i for i in row["sourceSteps"]]
                    for n, (actual, wanted) in enumerate(zip(frames, expected, strict=True)):
                        if actual != wanted:
                            separation = float(
                                np.abs(ref[ids == actual] - ref[ids == wanted]).mean()
                            )
                            disputed.append(
                                dict(index=n, actual=actual, wanted=wanted, sourceMAE=separation)
                            )
                    assert frames[0] == lo and frames[-1] >= hi
                    if row["term"] == "招待":
                        assert not disputed
                        if path.stem == "garden-serve1":
                            for term, k in [("美食", 5367), ("招待", 5382), ("好友", 5400)]:
                                assert frames[round(v["words"][term] * 30) - row["offset"]] == k
                    else:
                        assert frames[row["marker"] - row["offset"]] == target
                    print("disputed", disputed, flush=True)
                segments.append(
                    dict(
                        term=row["term"],
                        frames=frames,
                        mae=mae,
                        disputed=disputed,
                        exact=target in frames,
                        deltaMs=delta,
                        full=frames[0] <= lo and frames[-1] >= hi,
                        protected=[lo, hi],
                        offset=row["offset"],
                        target=target,
                    )
                )
            report[path.name] = dict(
                sha=file["sha"], segments=segments, lag=lag, correlation=float(corr)
            )
            print(
                path.name,
                [
                    (
                        x["term"],
                        x["frames"][0],
                        x["frames"][-1],
                        x["deltaMs"],
                        x["exact"],
                        x["full"],
                        round(max(x["mae"]), 2),
                    )
                    for x in segments
                ],
                flush=True,
            )
    out = Path(mkdtemp(dir=root, prefix="trace-"))
    s["s"]["lib"]["save"](
        out / "trace.json",
        dict(schemaVersion=1, parent=s["sha"](root / "sync.json"), report=report),
    )
    print(out)


if __name__ == "__main__":
    check(*map(Path, sys.argv[1:]))
