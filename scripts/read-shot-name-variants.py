"""One Chinese OCR pass per candidate frame per setting. Keep raw readings for ablation."""

import asyncio
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp
from time import perf_counter

import av
import numpy as np

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

t = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))
lib = t["lib"]
verified = t["verified"]
sha = t["sha"]
MODES = ("wide", "white", "border", "contrast")


def transform(im, key):
    if im.shape != (152, 546):
        raise ValueError("unexpected size")
    # Leave space before the first character. Keep the multiplication sign and quantity.
    area = im[16:140, 120:436]
    if key == "wide":
        return area
    if key == "white":
        return np.pad(255 - area, 24, constant_values=255)
    if key == "border":
        return np.pad(area, 24, constant_values=0)
    if key == "contrast":
        return np.clip((im.astype(float) - 128) * 1.6 + 105, 0, 255).astype(np.uint8)
    raise ValueError(key)


async def main(folder):
    scope = verified(folder / "scope.json")
    assert sha(folder / "readback.json") == scope["readback"]
    data = verified(folder / "readback.json")
    out = Path(mkdtemp(dir=folder, prefix="margin-"))
    print(out, flush=True)
    rows = []
    for r in data["rows"]:
        if not r["ocr"]:
            continue
        p = folder / f"{r['video']}-{r['line']}-{r['index']}-line.jpg"
        rows.append(
            dict(
                video=r["video"],
                line=r["line"],
                index=r["index"],
                frame=r["frame"],
                parent=sha(p),
                image=p.name,
                base=r["ocr"]["line"]["zh-Hans-CN"],
            )
        )
    if len(set(r["image"] for r in rows)) != len(rows):
        raise ValueError("duplicate")
    engine = WindowsOcrEngine(out)
    for key in MODES:
        start = perf_counter()
        path = out / key
        path.mkdir()
        paths = []
        for r in rows:
            with av.open(str(folder / r["image"])) as con:
                im = next(con.decode(video=0)).to_ndarray(format="gray")
            dest = path / r["image"]
            t["write"](transform(im, key), dest)
            paths.append(dest)
        readings = []
        for offset in range(0, len(paths), 150):
            chunk = paths[offset : offset + 150]
            batch = await engine.recognize(
                chunk, ("zh-Hans-CN",), CancellationContext("input", 300)
            )
            assert not batch.failed and sorted(r.index for r in batch.readings) == list(
                range(len(chunk))
            )
            for r in sorted(batch.readings, key=lambda v: v.index):
                readings.append(
                    dict(lines=[line.text for line in r.lines], sha=sha(chunk[r.index]))
                )
        lib["save"](
            out / (key + ".json"),
            dict(
                schemaVersion=1,
                readback=scope["readback"],
                seconds=perf_counter() - start,
                rows=rows,
                readings=readings,
            ),
        )
        print(
            key,
            len(readings),
            sum(any(t["score"]["exact_name"](x) for x in r["lines"]) for r in readings),
            flush=True,
        )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
