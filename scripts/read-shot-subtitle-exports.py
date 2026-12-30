"""Read actual subtitle exports at held-out timestamps using the frozen OCR input format."""

import asyncio
import runpy
import sys
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path
from tempfile import mkdtemp

import av

m = runpy.run_path(str(Path(__file__).with_name("read-shot-subtitle-space.py")))
read, sha = m["read"], m["sha"]


async def main(folder, out=None):
    if not out:
        out = Path(mkdtemp(dir=folder, prefix="check-"))
    print(out, flush=True)
    engine = m["WindowsOcrEngine"](out)
    for game in ("atom", "town"):
        plan = read(folder.parent / (game + ".json"))
        old = read(folder.parents[2] / (game + ".json"))
        assert plan["inputs"][0] == sha(folder.parents[2] / (game + ".json"))
        assert old["engine"] == asdict(engine.identity())
        for key in ("lane0", "local", "stable", "control"):
            video = folder / f"{game}-{key}.mp4"
            report = video.with_suffix(".json")
            if not report.exists():
                continue
            receipt = read(report)
            assert (
                receipt["source"] == sha(folder.parent / (game + ".json"))
                and sha(video) == receipt["video"]
            )
            target = out / report.name
            if target.exists():
                assert read(target)["receipt"] == sha(report)
                continue
            positions = {r["frame"] for r in plan["rows"] if r["role"] == "check"}
            paths = []
            rows = []
            with av.open(str(video)) as src:
                for i, f in enumerate(src.decode(video=0)):
                    if i not in positions:
                        continue
                    assert f.pts * f.time_base * 30 == i and (f.width, f.height) == (960, 540)
                    path = out / f"{game}-{key}-{i}.png"
                    codec = av.CodecContext.create("png", "w")
                    codec.width, codec.height = 960, 540
                    codec.pix_fmt = "rgb24"
                    codec.time_base = Fraction(1, 30)
                    path.write_bytes(bytes(codec.encode(f.reformat(format="rgb24"))[0]))
                    paths.append(path)
                    rows.append(dict(frame=i, file=path.name, sha=sha(path), readings={}))
            assert len(paths) == len(positions)
            langs = ("zh-Hans-CN", "en-US")
            r = await engine.recognize(
                paths, langs, m["CancellationContext"]("subtitle-output", 420)
            )
            assert not r.failed and len(r.readings) == 2 * len(rows)
            for item in r.readings:
                rows[item.index]["readings"][item.language] = [asdict(x) for x in item.lines]
            assert all(set(r["readings"]) == set(langs) for r in rows)
            m["s"]["lib"]["save"](target, dict(schemaVersion=1, receipt=sha(report), rows=rows))
            print(game, key, len(rows), flush=True)


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
