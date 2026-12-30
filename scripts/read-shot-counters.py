"""Split counters at the arrow using fixed 720p coordinates on a single HUD."""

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
LANG = ("en-US",)


async def main(root, mode="shift"):
    if mode not in {"shift", "original", "digits"}:
        raise ValueError(mode)
    out = Path(mkdtemp(dir=root, prefix=mode + "-"))
    print(out, flush=True)
    mf = next(Path("artifacts/test04").glob("runs/aa2e576*/media/media-manifest.json"))
    data = json.loads(mf.read_bytes())
    assert lib["sha"](Path(data["media"]["sourcePath"])) == data["media"]["sha256"]
    frames = data["images"]
    assert len(frames) == 117
    for i, f in enumerate(frames, 1):
        p = mf.parent / f["path"]
        assert p.name == f"frame-{i:06}.jpg" and lib["sha"](p) == f["sha256"]
    import av

    source = data["media"]["sourcePath"]
    with av.open(source) as src:
        video = src.streams.video[0]
        assert (video.width, video.height) == (1920, 1080)
        assert [f.pts for i, f in enumerate(src.decode(video=0)) if i % 30 == 0] == [
            r["pts"] for r in frames
        ]
    for key, box in [
        (side + str(scale), (x, 798, 36, 28, scale))
        for side, x in [("before", 94), ("after", 180)]
        for scale in [3, 5]
    ]:
        if mode == "original":
            box = (box[0], 792, 36, 24, box[4])
        if mode == "digits":
            box = (60 if key.startswith("before") else 118, 524, 28, 30, box[4])
        x, y, w, h, scale = box
        pad = 0 if mode == "digits" else 40
        folder = out / key
        folder.mkdir()
        args = [
            ".tools/ffmpeg/bin/ffmpeg.exe",
            "-v",
            "error",
            "-n",
            "-nostdin",
            "-i",
            source,
            "-frames:v",
            "117",
            "-vf",
            f"select='not(mod(n,30))',crop={w}:{h}:{x}:{y},scale={w * scale}:{h * scale}:flags=lanczos,format=gray,eq=contrast=2:brightness=-0.24,negate,pad=iw+40:ih+40:20:20:white",
            "-fps_mode",
            "passthrough",
            "-q:v",
            "3",
            "-threads",
            "1",
            str(folder / "%03d.jpg"),
        ]
        if mode == "original":
            args[args.index("-vf") + 1] = args[args.index("-vf") + 1].replace(
                "eq=contrast=2:brightness=-0.24,", ""
            )
        if mode == "digits":
            args[args.index("-i") : args.index("-frames:v")] = [
                "-start_number",
                "1",
                "-i",
                str(mf.parent / "frame-%06d.jpg"),
            ]
            args[args.index("-vf") + 1] = f"crop={w}:{h}:{x}:{y},scale={w * scale}:{h * scale}"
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
            assert r.language not in rows[r.index] and (r.width, r.height) == (
                w * scale + pad,
                h * scale + pad,
            )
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
                for i in (31, 32, 58, 59, 78, 79, 114, 115)
            ],
            flush=True,
        )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]), *sys.argv[2:]))
