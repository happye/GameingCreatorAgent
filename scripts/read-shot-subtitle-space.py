"""Freeze independent planning and inspection offsets for subtitle placement in rendered drafts."""

import asyncio
import runpy
import sys
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path
from tempfile import mkdtemp

import av

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read, sha = s["read"], s["sha"]


def sample(plan):
    positions = {}
    for i, r in enumerate(plan["lines"], 1):
        if not r["B"]["pick"]:
            continue
        for j in range(5):
            frame = r["offset"] + r["frames"] * (2 * j + 1) // 10
            assert frame not in positions and frame < r["offset"] + r["frames"]
            positions[frame] = dict(line=i, frame=frame, slot=j, role="check" if j % 2 else "plan")
    return positions


def extract(video, plan, out, positions=None):
    rows = sample(plan) if positions is None else positions
    with av.open(str(video)) as src:
        for i, f in enumerate(src.decode(video=0)):
            if i not in rows:
                continue
            assert f.pts * f.time_base * 30 == i and (f.width, f.height) == (960, 540)
            file = out / f"{video.stem}-{i}.png"
            codec = av.CodecContext.create("png", "w")
            codec.width, codec.height = 960, 540
            codec.pix_fmt = "rgb24"
            codec.time_base = Fraction(1, 30)
            file.write_bytes(bytes(codec.encode(f.reformat(format="rgb24"))[0]))
            rows[i].update(file=file.name, sha=sha(file))
    return list(rows.values())


async def main(folder):
    d = read(folder / "drafts.json")
    out = Path(mkdtemp(dir=folder, prefix="subtitles-"))
    print(out, flush=True)
    engine = WindowsOcrEngine(out)
    for game, plan in d["games"].items():
        if game == "nikki":
            continue
        video = folder / (game + ".mp4")
        receipt = read(folder / (game + ".json"))
        assert sha(video) == receipt["video"] and sha(folder / "drafts.json") == receipt["input"]
        rows = extract(video, plan, out)
        for start in range(0, len(rows), 60):
            chunk = rows[start : start + 60]
            langs = ("zh-Hans-CN", "en-US")
            result = await engine.recognize(
                [out / r["file"] for r in chunk], langs, CancellationContext("subtitle-check", 420)
            )
            assert not result.failed and len(result.readings) == 2 * len(chunk)
            for r in result.readings:
                assert r.width == 960 and r.height == 540
                chunk[r.index].setdefault("readings", {})[r.language] = [asdict(x) for x in r.lines]
            assert all(set(item["readings"]) == set(langs) for item in chunk)
        print(game, len(rows), sum(len(x["readings"]["zh-Hans-CN"]) for x in rows), flush=True)
        s["lib"]["save"](
            out / (game + ".json"),
            dict(
                schemaVersion=1,
                video=receipt["video"],
                source=receipt["input"],
                engine=asdict(engine.identity()),
                rows=rows,
            ),
        )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
