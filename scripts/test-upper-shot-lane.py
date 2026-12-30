"""Test a high caption lane only when every low one hits OCR on planning frames."""

import asyncio
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

b = runpy.run_path(str(Path(__file__).with_name("burn-shot-subtitles.py")))
m = b["s"]
score = runpy.run_path(str(Path(__file__).with_name("score-shot-subtitle-space.py")))
read, sha = m["read"], m["sha"]


def choose(costs, previous):
    if not all(any(row[lane] >= 12 for row in costs) for lane in range(3)):
        return previous
    if any(row[3] >= 12 for row in costs):
        return previous
    return 7


async def main(root):
    peer = root.parent
    folder = peer.parents[3]
    base = read(folder / "drafts.json")
    plan = base["games"]["town"]
    video = folder / "town.mp4"
    rec = read(folder / "town.json")
    assert rec["input"] == sha(folder / "drafts.json") and rec["video"] == sha(video)
    tied = read(peer / "town.json")
    source = read(peer.parent / "town.json")
    further = read(root / "results.json")
    assert further["results"]["town"]["input"] == sha(root / "town.json")
    assert tied["source"] == sha(peer.parent / "town.json") and read(root / "town.json")[
        "frozen"
    ] == sha(peer / "town.json")
    rows = source["rows"] + further["results"]["town"]["rows"]
    mapping = {r["frame"]: r for r in rows}
    assert len(mapping) == len(rows)
    out = Path(mkdtemp(dir=root, prefix="upper-"))
    print(out, flush=True)
    ass = out / "upper.ass"
    mask = out / "upper.mkv"
    old = tied["plan"]["lanes"]
    ass.write_text(m["script"](plan, [7] * len(old)), encoding="utf8")
    await m["encode"](mask, ass, rec["frames"])
    with av.open(str(mask)) as src:
        top = 540
        for i, f in enumerate(src.decode(video=0)):
            if i not in mapping:
                continue
            r = mapping[i]
            a = f.to_ndarray(format="gray").astype(np.int16)
            first = int(np.where(np.abs(a - a[0, 0]) > 20)[0].min())
            top = min(top, first)
            r["hits"].append(score["overlap"](f, r["boxes"]))
    assert top > 0
    selected = []
    for i, prev in enumerate(old, 1):
        costs = [r["hits"] for r in rows if r["line"] == i and r["role"] == "plan"]
        k = choose(costs, prev)
        selected.append(k)
        if k != prev:
            print(i, prev, k, costs, flush=True)

    def metric(layout):
        result = {}
        for role in ("plan", "check", "new"):
            values = [
                (
                    r["line"],
                    r["frame"],
                    r["hits"][3 if layout[r["line"] - 1] == 7 else layout[r["line"] - 1]],
                )
                for r in rows
                if r["role"] == role
            ]
            result[role] = dict(
                total=len(values),
                over=[v for v in values if v[2] >= 12],
                pixels=sum(v[2] for v in values),
            )
        return result

    print(top, metric(selected), flush=True)
    export = out / "safe.ass"
    export.write_text(m["script"](plan, selected), encoding="utf8")
    target = out / "town.mp4"
    await m["encode"](target, export, rec["frames"], video)
    assert b["audio"](video) == b["audio"](target)
    m["s"]["lib"]["save"](
        out / "report.json",
        dict(
            schemaVersion=1,
            source=sha(root / "results.json"),
            base=sha(peer / "town.json"),
            video=sha(target),
            subtitle=sha(export),
            mask=sha(mask),
            minY=top,
            old=old,
            new=selected,
            before=metric(old),
            after=metric(selected),
        ),
    )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
