"""V03: local paired OCR, retaining the full image and source coordinates."""

import asyncio
import hashlib
import json
import subprocess
import time
from dataclasses import asdict
from pathlib import Path

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

W = Path(".cache/scratch/shot95")
OUT = W / "v03"
RUNS = ("005ca06", "78cb4df", "8fe5041", "aa2e576")
LANG = ("en-US", "zh-Hans-CN")
VARIANTS = {
    "native": (None, 0, 0),
    "wide": ("scale=1280:720", 3, 0),
    "small": ("scale=640:360", 3, 0),
    "compressed": ("scale=1280:720", 12, 0),
    "bottom": ("crop=1280:240:0:480", 3, 480),
}


for panel, x, y in (("hud", 0, 360), ("display", 320, 0)):
    for scale in (1, 2):
        VARIANTS[panel + str(scale)] = (
            f"crop=640:360:{x}:{y},scale={640 * scale}:{360 * scale}",
            3,
            y,
        )


def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()


def prepare(run, mf, variant):
    data = json.loads(mf.read_bytes())
    frames = data["images"][:45]
    originals = [mf.parent / f["path"] for f in frames]
    assert len(frames) == 45
    for i, (p, f) in enumerate(zip(originals, frames, strict=True), 1):
        assert p.name == f"frame-{i:06}.jpg" and digest(p) == f["sha256"]
    vf, q, y = VARIANTS[variant]
    paths = originals
    if vf:
        dest = OUT / run / variant
        dest.mkdir(parents=True, exist_ok=True)
        subprocess.run(
            [
                ".tools/ffmpeg/bin/ffmpeg.exe",
                "-nostdin",
                "-loglevel",
                "error",
                "-y",
                "-start_number",
                "1",
                "-i",
                str(mf.parent / "frame-%06d.jpg"),
                "-frames:v",
                "45",
                "-vf",
                vf,
                "-q:v",
                str(q),
                "-threads",
                "1",
                str(dest / "%03d.jpg"),
            ],
            check=True,
        )
        paths = [dest / f"{i:03}.jpg" for i in range(1, 46)]
    return paths, [
        dict(
            id=f["evidenceId"],
            time=f["sourceUs"],
            source=data["media"]["sha256"],
            parent=f["sha256"],
            sha=digest(p),
            bytes=p.stat().st_size,
            y=y,
            x=320 if variant.startswith("display") else 0,
        )
        for p, f in zip(paths, frames, strict=True)
    ]


async def main():
    OUT.mkdir(parents=True, exist_ok=True)
    cuts = json.loads((W.parent / "observations/cuts.json").read_bytes())
    for variant in VARIANTS:
        start = time.monotonic()
        out = OUT / (variant + ".json")
        if out.exists() and out.with_suffix(".json.sha256").exists():
            assert digest(out) == out.with_suffix(".json.sha256").read_text()
            saved = json.loads(out.read_bytes())
            assert saved["settings"] == list(VARIANTS[variant]) and saved["languages"] == list(LANG)
            assert [r["parent"] for r in saved["rows"]] == [
                f["sha256"]
                for run in RUNS
                for f in json.loads(Path(cuts[run]["manifest"]).read_bytes())["images"][:45]
            ]
            continue
        paths, rows = [], []
        for run in RUNS:
            ps, rs = prepare(run, Path(cuts[run]["manifest"]), variant)
            paths.extend(ps)
            rows.extend(rs)
        batch = await WindowsOcrEngine(OUT).recognize(paths, LANG, CancellationContext("v03", 900))
        assert not batch.failed and {(r.index, r.language) for r in batch.readings} == {
            (i, lng) for i in range(180) for lng in LANG
        }
        for r in batch.readings:
            expected = {"small": (640, 360), "bottom": (1280, 240)}.get(variant, (1280, 720))
            if variant.endswith("1"):
                expected = (640, 360)
            assert (r.width, r.height) == expected
            rows[r.index][r.language] = asdict(r)
        raw = json.dumps(
            dict(version=1, variant=variant, settings=VARIANTS[variant], languages=LANG, rows=rows),
            ensure_ascii=False,
        ).encode()
        out.write_bytes(raw)
        out.with_suffix(".json.sha256").write_text(digest(out), encoding="ascii")
        print(
            variant,
            len(batch.readings),
            sum(r["bytes"] for r in rows),
            round(time.monotonic() - start, 2),
            flush=True,
        )


if __name__ == "__main__":
    asyncio.run(main())
