"""Compare single JPEG, one-pass source resize and motion-gated temporal crops."""

import asyncio
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

t = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))
lib = t["lib"]
verified = t["verified"]
sha = t["sha"]


def region(r, im):
    # Same 640x360 icon coordinates as the locator, but resample the original luma only once.
    x, y = r["x"], r["y"]
    h, w = im.shape
    x0, x1 = round((x + 8) * w / 640), round((x + 49) * w / 640)
    y0, y1 = round((y - 8) * h / 360), round((y + 10) * h / 360)
    frame = av.VideoFrame.from_ndarray(np.ascontiguousarray(im[y0:y1, x0:x1]), format="gray")
    return frame.to_ndarray(width=246, height=108, format="gray")


def relative(im):
    x = im.astype(np.float32)
    x = x - x.mean()
    return x / max(1.0, np.linalg.norm(x))


def fuse(group, center, limit=0.85):
    meta, im = group[center]
    ref = relative(im)
    stack = [im]
    for delta in [-1, 1]:
        for n in (1, 2):
            i = center + n * delta
            if not 0 <= i < len(group):
                break
            row, candidate = group[i]
            if (
                row["video"] != meta["video"]
                or row["line"] != meta["line"]
                or row["frame"] != meta["frame"] + n * delta
                or abs(row["y"] - meta["y"]) > 2
                or abs(row["x"] - meta["x"]) > 2
            ):
                break
            if (ref * relative(candidate)).sum() < limit:
                break
            stack.append(candidate)
    return np.rint(np.mean(stack, axis=0)).astype(np.uint8), len(stack)


async def main(folder, draft, merged):
    study = verified(folder / "readback.json")
    paths = {k: p for k, (p, _) in t["inputs"](draft).items()}
    paths["merged"] = merged / "nikki.mp4"
    out = Path(mkdtemp(dir=folder, prefix="aligned-"))
    print(out, flush=True)
    group = []
    for key in dict.fromkeys(r["video"] for r in study["rows"]):
        path = paths[key]
        assert sha(path) == study["inputs"][key]
        wanted = {r["frame"]: r for r in study["rows"] if r["video"] == key and r["ocr"]}
        with av.open(str(path)) as src:
            for j, f in enumerate(src.decode(video=0)):
                if j in wanted:
                    assert f.pts * f.time_base * 30 == j
                    r = wanted[j]
                    group.append((r, region(r, f.to_ndarray(format="gray"))))
    assert len(group) == sum(bool(r["ocr"]) for r in study["rows"])
    engine = WindowsOcrEngine(out)
    for mode in ("single", "aligned"):
        dest = out / mode
        dest.mkdir()
        rows = []
        files = []
        for i, (r, im) in enumerate(group):
            patch, n = (im, 1) if mode == "single" else fuse(group, i)
            p = dest / f"{i:04d}.jpg"
            t["write"](np.pad(patch, 24, constant_values=0), p)
            rows.append(
                dict(
                    video=r["video"],
                    line=r["line"],
                    frame=r["frame"],
                    index=r["index"],
                    contributors=n,
                    sha=sha(p),
                )
            )
            files.append(p)
        for offset in range(0, len(files), 150):
            chunk = files[offset : offset + 150]
            res = await engine.recognize(
                chunk, ("zh-Hans-CN",), CancellationContext("time-stack", 300)
            )
            assert not res.failed and sorted(a.index for a in res.readings) == list(
                range(len(chunk))
            )
            for a in res.readings:
                row = rows[offset + a.index]
                row["lines"] = [x.text for x in a.lines]
                row["name"] = any(t["score"]["exact_name"](x) for x in row["lines"])
        print(
            mode,
            len(rows),
            sum(x["name"] for x in rows),
            sum(x["contributors"] > 1 for x in rows),
            flush=True,
        )
        lib["save"](
            out / (mode + ".json"),
            dict(schemaVersion=1, input=sha(folder / "readback.json"), rows=rows),
        )


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
