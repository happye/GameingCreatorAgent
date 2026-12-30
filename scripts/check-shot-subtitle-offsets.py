"""Freeze independent planning and inspection offsets for subtitle placement in rendered drafts."""

import asyncio
import runpy
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read, sha = s["read"], s["sha"]


def sample(plan):
    positions = {}
    for i, r in enumerate(plan["lines"], 1):
        if not r["B"]["pick"]:
            continue
        for j in (1, 2, 3, 4):
            frame = r["offset"] + r["frames"] * j // 5
            assert frame not in positions and frame < r["offset"] + r["frames"]
            positions[frame] = dict(line=i, frame=frame, slot=j, role="new")
    return positions


extract = runpy.run_path(str(Path(__file__).with_name("read-shot-subtitle-space.py")))["extract"]


async def main(peer):
    folder = peer.parents[3]
    d = read(folder / "drafts.json")
    out = Path(mkdtemp(dir=peer, prefix="further-"))
    print(out, flush=True)
    engine = WindowsOcrEngine(out)
    for game, plan in d["games"].items():
        if game == "nikki":
            continue
        video = folder / (game + ".mp4")
        receipt = read(folder / (game + ".json"))
        assert sha(video) == receipt["video"] and sha(folder / "drafts.json") == receipt["input"]
        selected = read(peer / (game + ".json"))
        old = read(peer.parent / (game + ".json"))
        assert selected["source"] == sha(peer.parent / (game + ".json"))
        assert set(sample(plan)).isdisjoint(r["frame"] for r in old["rows"])
        rows = extract(video, plan, out, positions=sample(plan))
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
                frozen=sha(peer / (game + ".json")),
                engine=asdict(engine.identity()),
                rows=rows,
            ),
        )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
