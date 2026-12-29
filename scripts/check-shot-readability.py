"""Local, frame-by-frame readback of the fish award region in exported calibration clips."""

import asyncio
import hashlib
import json
import re
import sys
import unicodedata
from pathlib import Path
from tempfile import TemporaryDirectory

import av

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine


def longest(times):
    best = count = 0
    last = -2
    for t in times:
        count = count + 1 if t == last + 1 else 1
        last = t
        best = max(best, count)
    return best


def matches(lines):
    normalized = [unicodedata.normalize("NFKC", s).replace(" ", "") for s in lines]
    return any("海鲈鱼" in s for s in normalized), any(
        re.search(r"海鲈鱼\+1(?!\d)", s) for s in normalized
    )


async def main(folder, scale=3):
    assert scale in (2, 3, 4)
    study = folder / "sync.json"
    assert (
        hashlib.sha256(study.read_bytes()).hexdigest()
        == study.with_suffix(".json.sha256").read_text()
    )
    results = {}
    for file in json.loads(study.read_bytes())["files"]:
        if not file["name"].startswith("fish-"):
            continue
        path = folder / file["name"]
        assert hashlib.sha256(path.read_bytes()).hexdigest() == file["sha"]
        with TemporaryDirectory(dir=folder) as tmp:
            paths = []
            with av.open(str(path)) as video:
                encoder = av.CodecContext.create("mjpeg", "w")
                encoder.width, encoder.height = 320 * scale, 140 * scale
                encoder.pix_fmt = "yuvj420p"
                from fractions import Fraction

                encoder.time_base = Fraction(1, 30)
                for i, f in enumerate(video.decode(video=0)):
                    assert abs(float(f.pts * f.time_base) - i / 30) < 0.001
                    crop = f.to_ndarray(format="rgb24")[120:260, 480:800]
                    frame = av.VideoFrame.from_ndarray(crop, format="rgb24").reformat(
                        width=320 * scale, height=140 * scale, format="yuvj420p"
                    )
                    p = Path(tmp) / f"{i}.jpg"
                    p.write_bytes(b"".join(bytes(x) for x in encoder.encode(frame)))
                    paths.append(p)
            assert len(paths) == file["frames"]
            batch = await WindowsOcrEngine(folder).recognize(
                paths, ("en-US", "zh-Hans-CN"), CancellationContext("readback", 300)
            )
            assert not batch.failed and len(batch.readings) == 2 * len(paths)
            texts = [[] for _ in paths]
            for r in batch.readings:
                texts[r.index].extend(line.text for line in r.lines)
            counts = [[i for i, t in enumerate(texts) if matches(t)[n]] for n in range(2)]
            results[path.name] = dict(
                sha=file["sha"], texts=texts, objectFrames=counts[0], fullFrames=counts[1]
            )
            print(path.name, [(len(c), longest(c), c[:1], c[-1:]) for c in counts], flush=True)
    out = folder / ("readability.json" if scale == 3 else f"readability-{scale}.json")
    raw = json.dumps(
        dict(version=1, crop=[480, 120, 320, 140], scale=scale, results=results), ensure_ascii=False
    ).encode()
    out.write_bytes(raw)
    out.with_suffix(".json.sha256").write_text(hashlib.sha256(raw).hexdigest(), encoding="ascii")


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 3))
