"""Re-read both sides without target values. Keep every raw local response."""

import asyncio
import runpy
import sys
import time
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

r = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))
read, sha = r["verified"], r["sha"]


def regions(f, x, y):
    img = f.to_ndarray(width=1920, height=1080, format="gray")
    x, y = 3 * x, 3 * y
    if not 45 <= x <= 1670 or not 45 <= y <= 1030:
        return
    for side, dx in (("left", 31), ("right", 117)):
        roi = img[y - 8 : y + 24, x + dx : x + dx + 33]
        a = av.VideoFrame.from_ndarray(np.ascontiguousarray(roi), format="gray").to_ndarray(
            width=132, height=128, format="gray"
        )
        for mode, patch in [
            ("gray", 255 - a),
            ("white", np.where(a >= 184, 0, 255).astype("uint8")),
        ]:
            yield side, mode, np.pad(patch, 24, constant_values=255)


async def main(page, *folders):
    study = read(page / "review.json")
    assert study["readback"] == [sha(f / "readback.json") for f in folders]
    out = Path(mkdtemp(dir=page.parent, prefix="field-"))
    print(out, flush=True)
    engine = WindowsOcrEngine(out)
    for folder in folders:
        audit = read(folder / "readback.json")
        for key in ("normal", "slow"):
            if key not in audit["inputs"]:
                continue
            video = page.parent / key / "video.mp4"
            assert sha(video) == audit["inputs"][key]
            rows = [x for x in audit["rows"] if x["video"] == key]
            paths = []
            mapping = []
            output = [{} for x in rows]
            started = time.monotonic()
            with av.open(str(video)) as src:
                for i, (row, f) in enumerate(zip(rows, src.decode(video=0), strict=True)):
                    assert i == row["frame"] == f.pts * f.time_base * 30
                    if row["score"] < 0.9:
                        continue
                    for side, mode, patch in regions(f, row["x"], row["y"]):
                        path = out / f"{key}-{i}-{side}-{mode}.jpg"
                        r["write"](patch, path)
                        paths.append(path)
                        mapping.append((i, side, mode))
            for start in range(0, len(paths), 140):
                chunk = paths[start : start + 140]
                reply = await engine.recognize(chunk, ("en-US",), CancellationContext("field", 300))
                assert not reply.failed and len(reply.readings) == len(chunk)
                for result in reply.readings:
                    i, side, mode = mapping[start + result.index]
                    output[i].setdefault(mode, {})[side] = [x.text for x in result.lines]
            elapsed = time.monotonic() - started
            r["lib"]["save"](
                out / (key + ".json"),
                dict(
                    schemaVersion=1,
                    readback=sha(folder / "readback.json"),
                    video=sha(video),
                    rows=output,
                    elapsed=elapsed,
                    crops=len(paths),
                ),
            )
            print(key, len(paths), elapsed, flush=True)


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
