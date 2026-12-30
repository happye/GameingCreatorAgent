"""V03. Development references read in native DAMAGE row, never inferred from COMBO."""

import asyncio
import re
import runpy
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))
KEY = "b23d2bd3369f735bd7db076da14a980da58d2897f03f7baba4849fe489fed8bb"
DAMAGE = [
    2931,
    3042,
    3114,
    3137,
    3301,
    3411,
    3477,
    3511,
    3523,
    3525,
    3525,
    3708,
    3830,
    3904,
    3942,
    3956,
    3958,
    3958,
    4020,
    4115,
    4175,
    4209,
    4225,
    4229,
    4229,
]


def views(im):
    yield from number_views(im[386:422, 581:675])


def number_views(a):
    yield "native", a
    b = av.VideoFrame.from_ndarray(np.ascontiguousarray(a), format="rgb24").to_ndarray(
        width=376, height=144, format="rgb24"
    )
    yield "zoom", b
    for name, x in [("inverse", b.mean(2)), ("white", b.min(2)), ("stroke", b.min(2))]:
        if name == "stroke":
            x = np.clip((x.astype(float) - 183) * 5, 0, 255)
        yield (
            name,
            np.pad(
                np.repeat((255 - x.astype(np.uint8))[:, :, None], 3, 2),
                ((20, 20), (20, 20), (0, 0)),
                constant_values=255,
            ),
        )


async def run(folder):
    out = Path(mkdtemp(dir=folder, prefix="damage-"))
    print(out, flush=True)
    ts = s["read"](folder / (KEY + ".json"))["times"]
    rows = []
    paths = []
    for i, im in s["frames"](folder, KEY, range(302, 327), 1920, 1080, None):
        s["write"](out / f"{i}.png", im[310:440, 390:720])
        for mode, a in views(im):
            path = out / f"{mode}-{i}.png"
            s["write"](path, a)
            paths.append(path)
            rows.append(
                dict(frame=i, us=ts[i], mode=mode, target=DAMAGE[i - 302], sha=s["sha"](path))
            )
    ocr = await WindowsOcrEngine(out).recognize(
        paths, ("en-US",), CancellationContext("damage", 300)
    )
    assert not ocr.failed and len(ocr.readings) == len(paths)
    for r in ocr.readings:
        row = rows[r.index]
        row["reading"] = asdict(r)
        txt = "".join(line["text"] for line in row["reading"]["lines"]).replace(" ", "")
        row["value"] = int(txt) if re.fullmatch(r"[0-9]{4}", txt) else None
    s["s"]["lib"]["save"](out / "rows.json", dict(schemaVersion=1, source=KEY, rows=rows))
    for mode in sorted({x["mode"] for x in rows}):
        g = [x for x in rows if x["mode"] == mode]
        print(
            mode,
            sum(x["value"] == x["target"] for x in g),
            sum(x["value"] is None for x in g),
            [x["value"] for x in g if x["value"] and x["value"] != x["target"]],
        )


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1])))
