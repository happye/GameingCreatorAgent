"""Decode every output frame, compare source and measure spoken numeral overlap."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

e = runpy.run_path(str(Path(__file__).with_name("align-shot-damage.py")))
s = e["s"]
w = runpy.run_path(str(Path(__file__).with_name("align-shot-words.py")))


def run(root, reference):
    records = {k: s["read"](root / f"{k}.json") for k in ("center", "onset", "slow")}
    ref = s["read"](reference / "bind.json")
    labels = {int(i): v for g in ref["references"].values() for i, v in g.items()}
    ids = {i for r in records.values() for p in r["plans"] for i in p["frames"]}
    key = records["center"]["source"]
    frames = dict(s["frames"](root.parents[5], key, ids, 160, 90, None))
    voice = w["pcm"](root / "voice.wav")
    out = Path(mkdtemp(dir=root, prefix="qc-"))
    print(out, flush=True)
    results = {}
    for mode, r in records.items():
        clip = root / f"{mode}.mp4"
        assert (
            s["sha"](clip) == r["sha"]
            and r["source"] == key
            and s["sha"](root / "voice.wav") == r["audio"]
        )
        with av.open(str(clip)) as src:
            sound = np.concatenate([f.to_ndarray().reshape(-1) for f in src.decode(audio=0)])
        lag, similarity = w["correlate"](sound, voice)
        seq = [i for p in r["plans"] for i in p["frames"]]
        errors = []
        with av.open(str(clip)) as src:
            for j, frame in enumerate(src.decode(video=0)):
                assert frame.pts * frame.time_base * 30 == j
                im = frame.to_ndarray(width=160, height=90, format="rgb24").astype(float)
                errors.append(float(abs(im - frames[seq[j]]).mean()))
        assert len(errors) == len(seq) and len(voice) == len(seq) * 735
        coverage = []
        for p in r["plans"]:
            visible = [labels.get(i) == p["value"] for i in p["frames"]]
            positions = [i for i, v in enumerate(visible) if v]
            coverage.append(
                dict(
                    value=p["value"],
                    onsetDelta=positions[0] - p["start"],
                    covered=sum(visible[p["start"] : p["stop"]]),
                    duration=p["stop"] - p["start"],
                    total=sum(visible),
                )
            )
        print(mode, lag, round(float(similarity), 5), max(errors), coverage)
        results[mode] = dict(
            clip=r["sha"], errors=errors, lag=lag, correlation=float(similarity), coverage=coverage
        )
        assert abs(lag) <= 1 and similarity > 0.99 and max(errors) < 3
    s["s"]["lib"]["save"](
        out / "qc.json",
        dict(schemaVersion=1, reference=s["sha"](reference / "bind.json"), results=results),
    )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
