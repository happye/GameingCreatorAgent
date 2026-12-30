"""Read the same 117 frames using fixed region variants on Windows, without model requests."""

import asyncio
import json
import runpy
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

lib = runpy.run_path(str(Path(__file__).with_name("probe-shot-library.py")))
LANG = ("zh-Hans-CN", "en-US")


async def main(root):
    out = Path(mkdtemp(dir=root, prefix="pickup-"))
    print(out, flush=True)
    mf = next(Path("artifacts/test04").glob("runs/aa2e576*/media/media-manifest.json"))
    data = json.loads(mf.read_bytes())
    assert lib["sha"](Path(data["media"]["sourcePath"])) == data["media"]["sha256"]
    frames = data["images"]
    assert len(frames) == 117
    for i, f in enumerate(frames, 1):
        p = mf.parent / f["path"]
        assert p.name == f"frame-{i:06}.jpg" and lib["sha"](p) == f["sha256"]
    for key, box in [
        ("bottom", (0, 480, 1280, 240, 1)),
        ("fixed", (0, 480, 320, 140, 1)),
        ("double", (0, 480, 320, 140, 2)),
        ("triple", (0, 480, 320, 140, 3)),
    ]:
        x, y, w, h, scale = box
        folder = out / key
        folder.mkdir()
        args = [
            ".tools/ffmpeg/bin/ffmpeg.exe",
            "-v",
            "error",
            "-n",
            "-nostdin",
            "-start_number",
            "1",
            "-i",
            str(mf.parent / "frame-%06d.jpg"),
            "-frames:v",
            "117",
            "-vf",
            f"crop={w}:{h}:{x}:{y},scale={w * scale}:{h * scale}",
            "-q:v",
            "3",
            "-threads",
            "1",
            str(folder / "%03d.jpg"),
        ]
        subprocess.run(args, check=True)
        paths = sorted(folder.glob("*.jpg"))
        assert len(paths) == len(frames)
        rows = [
            dict(parent=f["sha256"], us=f["sourceUs"], pts=f["pts"], sha=lib["sha"](p))
            for f, p in zip(frames, paths, strict=True)
        ]
        result = await WindowsOcrEngine(out).recognize(
            paths, LANG, CancellationContext("pickup", 300)
        )
        assert not result.failed and len(result.readings) == len(rows) * len(LANG)
        for r in result.readings:
            assert r.language not in rows[r.index] and (r.width, r.height) == (w * scale, h * scale)
            rows[r.index][r.language] = asdict(r)
        lib["save"](
            out / (key + ".json"),
            dict(
                schemaVersion=1,
                source=data["media"]["sha256"],
                manifest=lib["sha"](mf),
                box=box,
                rows=rows,
            ),
        )
        print(
            key,
            [
                "/".join(line["text"].replace(" ", "") for line in rows[i][LANG[0]]["lines"])[:40]
                for i in (29, 58, 112, 114)
            ],
            flush=True,
        )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
