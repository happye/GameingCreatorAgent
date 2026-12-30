"""Additional 4 Hz inspections of only the sentences changed by the high lane."""

import asyncio
import runpy
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp

import av

u = runpy.run_path(str(Path(__file__).with_name("test-upper-shot-lane.py")))
ocr = runpy.run_path(str(Path(__file__).with_name("read-shot-subtitle-space.py")))
read, sha = u["read"], u["sha"]


async def main(root):
    report = read(root / "report.json")
    early = root.parents[2]
    folder = root.parents[5]
    mask = root.parents[3]
    source = read(early / "town.json")
    later = read(root.parent / "town.json")
    original = read(folder / "drafts.json")
    assert source["inputs"][1] == sha(mask / "town.json")
    assert (
        sha(root / "upper.mkv") == report["mask"]
        and sha(root.parent / "results.json") == report["source"]
    )
    assert later["source"] == sha(folder / "drafts.json") and later["video"] == sha(
        folder / "town.mp4"
    )
    used = {r["frame"] for group in [source, later] for r in group["rows"]}
    rows = {}
    for i, (a, b, line) in enumerate(
        zip(report["old"], report["new"], original["games"]["town"]["lines"], strict=True), 1
    ):
        if a == b:
            continue
        for f in range(line["frames"]):
            idx = line["offset"] + f
            if f % 15 not in (3, 11) or idx in used:
                continue
            rows[idx] = dict(line=i, frame=idx, old=a)
    out = Path(mkdtemp(dir=root, prefix="dense-"))
    print(out, flush=True)
    frames = ocr["extract"](folder / "town.mp4", None, out, positions=rows)
    engine = ocr["WindowsOcrEngine"](out)
    assert later["engine"] == asdict(engine.identity())
    paths = [out / r["file"] for r in frames]
    result = await engine.recognize(
        paths, ("zh-Hans-CN", "en-US"), ocr["CancellationContext"]("high-lane", 300)
    )
    assert not result.failed and len(result.readings) == 2 * len(paths)
    for r in result.readings:
        frames[r.index].setdefault("readings", {})[r.language] = [asdict(x) for x in r.lines]
    for r in frames:
        r["boxes"] = u["score"]["boxes"](r)
        r["hits"] = {}
    files = read(mask / "town.json")["paths"]
    for k in [0, 1, 7]:
        path = root / "upper.mkv" if k == 7 else mask / files[k]["file"]
        if k != 7:
            assert sha(path) == files[k]["sha"]
        with av.open(str(path)) as src:
            for j, f in enumerate(src.decode(video=0)):
                if j not in rows:
                    continue
                row = rows[j]
                if k not in (7, row["old"]):
                    continue
                assert round(f.pts * f.time_base * 30) == j
                row["hits"]["after" if k == 7 else "before"] = u["score"]["overlap"](
                    f, row["boxes"]
                )
    for i in sorted({r["line"] for r in frames}):
        part = [r for r in frames if r["line"] == i]
        print(
            i,
            len(part),
            [
                (k, len([r for r in part if r["hits"][k] >= 12]), sum(r["hits"][k] for r in part))
                for k in ("before", "after")
            ],
            [(r["frame"], r["hits"]["after"]) for r in part if r["hits"]["after"] >= 12][:6],
        )
    ocr["s"]["lib"]["save"](
        out / "dense.json", dict(schemaVersion=1, source=sha(root / "report.json"), rows=frames)
    )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
