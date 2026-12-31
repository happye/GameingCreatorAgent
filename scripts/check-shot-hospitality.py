"""Score isolated meal candidates against observed source frames after retrieval."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

m = runpy.run_path(str(Path(__file__).with_name("check-shot-fish-motion.py")))
s = m["s"]
a = m["a"]
w = m["w"]


def check(folder, transfer, reference):
    trial = s["read"](folder / "trial.json")
    lead = s["read"](folder.parent / "lead.json")
    base = folder.parents[2] / "sync.json"
    original = w["checked"](base)
    ref = w["checked"](reference / "sync.json")
    assert trial["parent"] == s["sha"](folder.parent / "lead.json")
    assert ref["parent"] == s["sha"](base)
    anchor = next(x for x in ref["files"] if x["name"] == "garden-serve1.mp4")["layout"][-1]
    run = anchor["run"]
    key = original["media"][run]["sha256"]
    lo, hi = anchor["protected"]
    clocks = {}
    for k, media in original["media"].items():
        sha = media["sha256"]
        src = transfer / (sha + ".json")
        assert s["sha"](src) == lead["clocks"][sha]
        assert s["sha"](Path(media["sourcePath"])) == sha
        clocks[k] = s["read"](src)
    clock = clocks[run]["times"]
    v = original["voices"]["garden"]
    wav = a["JOBS"] / v["job"] / "result/narration.wav"
    assert s["sha"](wav) == trial["voice"] == v["sha"]
    voice = a["pcm"](wav)[v["start"] : v["end"]]
    ranks = {}
    for name, arms in lead["ranks"].items():
        for arm, candidates in arms.items():
            entries = []
            for rank, k in enumerate(candidates, 1):
                h = lead["rows"][k]
                if h["sha"] != key or not (clock[lo] <= h["start"] < clock[lo] + 4_000_000):
                    continue
                endspan = round(anchor["count"] * 1e6 / 30)
                metrics = {}
                for method, pos in h["starts"].items():
                    start = clock[pos]
                    metrics[method] = dict(
                        offset=pos - lo,
                        complete=start <= clock[lo] and start + endspan > clock[hi],
                        beforeCut=max(0, lo - pos),
                    )
                entries.append(dict(rank=rank, key=k, metrics=metrics))
            ranks[name + "-" + arm] = entries
    rows = {}
    for file in trial["files"]:
        p = folder / file["name"]
        assert s["sha"](p) == file["sha"]
        with av.open(str(p)) as video:
            samples = np.concatenate([x.to_ndarray().ravel() for x in video.decode(audio=0)])
        lag, corr = a["correlate"](samples, voice)
        assert lag == 0 and corr > 0.99
        q = file["layout"][-1]
        start = int(q["start"])
        ids, refimgs = m["reference"](clocks[q["run"]], start - 1, start + 3)
        frames, errors = m["trace"](p, ids, refimgs, q["offset"], q["count"])
        assert len(frames) == q["count"]
        disputed = [j for j, i in enumerate(frames) if i != q["first"] + q["sourceSteps"][j]]
        spoken = {
            word: frames[round(v["words"][word] * 30) - q["offset"]]
            for word in ("美食", "招待", "好友")
        }
        correctSource = q["run"] == run
        full = (
            correctSource
            and frames[0] <= lo
            and frames[-1] >= hi
            and all(a1 < b1 for a1, b1 in zip(frames, frames[1:], strict=False))
        )
        rows[p.name] = dict(
            frames=frames,
            mae=errors,
            disputed=disputed,
            spoken=spoken,
            correctSource=correctSource,
            full=full,
            lag=lag,
            correlation=float(corr),
        )
        print(p.name, full, spoken, disputed, round(max(errors), 2))
    print(
        "script",
        [
            (k, [x["rank"] for x in ranks["script-E-" + k]])
            for k in ("raw", "food", "pair", "handoff")
        ],
    )
    out = Path(mkdtemp(dir=folder, prefix="verify-"))
    s["s"]["lib"]["save"](
        out / "verify.json",
        dict(
            schemaVersion=1,
            parent=s["sha"](folder / "trial.json"),
            reference=s["sha"](reference / "sync.json"),
            ranks=ranks,
            rows=rows,
        ),
    )
    print(out)


if __name__ == "__main__":
    check(*map(Path, sys.argv[1:]))
