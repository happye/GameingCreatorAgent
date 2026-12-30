"""Verify changes to six outer handles on re-encoded video and compare with first render."""

import runpy
import sys
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("guard-shot-retiming.py")))
px = s["px"]
sha = s["sha"]
read = s["read"]


def write_patch(frame, path):
    enc = av.CodecContext.create("mjpeg", "w")
    enc.width, enc.height = 320, 180
    enc.pix_fmt = "yuvj420p"
    enc.time_base = Fraction(1, 30)
    path.write_bytes(
        bytes(enc.encode(frame.reformat(width=320, height=180, format=enc.pix_fmt))[0])
    )


def main(root, base):
    plan = read(root / "drafts.json")
    assert plan["pixels"] == sha(base / "pixels.json")
    before = read(base / "pixels.json")
    results = {}
    for game, data in plan["games"].items():
        digest = read(root / (game + ".json"))
        assert digest["input"] == sha(root / "drafts.json")
        assert digest["video"] == sha(root / (game + ".mp4"))
        assert sha(base / (game + ".mp4")) == before["results"][game]["new"]
        images = px["frames"](root / (game + ".mp4"))
        assert len(images) == digest["frames"]
        details = []
        wanted = set()
        for e in plan["results"][game]["edits"]:
            line = e["line"]
            (old,) = [c for c in before["results"][game]["checks"] if c["line"] == line]
            row = data["lines"][line - 1]
            a = row["offset"]
            b = a + row["frames"]
            shift = e["after"]
            assert a == old["start"] and b == old["end"] and e["before"] == old["shift"]
            extra = images[b - shift - 1 : b] if shift > 0 else images[a : a - shift + 1]
            start, end = (a, a + 30) if old["shift"] < 0 else (b - 30, b)
            left = px["deltas"](images[start:end])
            peak = float(px["deltas"](extra).max()) if shift else None
            j = old["jump"]
            wanted.update((j - 1, j))
            details.append(
                dict(
                    line=line,
                    old=old["peak"],
                    peak=peak,
                    outer30=float(left.max()),
                    boundary=j,
                    start=a,
                    end=b,
                    before=e["before"],
                    after=shift,
                )
            )
            print(
                game,
                line,
                round(old["peak"], 2),
                None if peak is None else round(peak, 2),
                round(float(left.max()), 2),
                flush=True,
            )
        stills = []
        for idx, folder in enumerate((base, root)):
            with av.open(str(folder / (game + ".mp4"))) as src:
                remaining = wanted.copy()
                for j, f in enumerate(src.decode(video=0)):
                    if j not in remaining:
                        continue
                    assert f.pts * f.time_base * 30 == j
                    path = root / f"{game}-{idx}-{j}.jpg"
                    write_patch(f, path)
                    stills.append(dict(file=path.name, sha=sha(path)))
                    remaining.remove(j)
                    if not remaining:
                        break
                assert not remaining
        repeated = px["inspect"](images, plan["results"][game]["pairs"])
        assert all(np.isfinite(x["median"]) for x in repeated)
        results[game] = dict(
            video=digest["video"],
            old=before["results"][game]["new"],
            checks=details,
            stills=stills,
            repeated=repeated,
        )
    s["s"]["lib"]["save"](
        root / "guarded.json",
        dict(schemaVersion=1, source=sha(root / "drafts.json"), results=results),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
