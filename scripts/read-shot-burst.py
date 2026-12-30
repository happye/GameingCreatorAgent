"""V03. Sparse discovery and local expansion on a known HUD, offline only."""

import asyncio
import re
import runpy
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp

d = runpy.run_path(str(Path(__file__).with_name("read-shot-damage.py")))
s = d["s"]
KEY = d["KEY"]


def choose(values):
    options = {v for v in values if v is not None}
    return next(iter(options)) if len(options) == 1 else None


async def run(folder):
    out = Path(mkdtemp(dir=folder, prefix="burst-"))
    print(out, flush=True)
    src = s["read"](folder / (KEY + ".json"))
    ts = src["times"]
    pos = {t: i for i, t in enumerate(ts)}
    base = {pos[t] for t in src["base"]}
    records = {}

    async def batch(ids):
        if not ids:
            return
        paths = []
        info = []
        for i, im in s["frames"](folder, KEY, ids, 1920, 1080, None):
            raw = out / f"{i}.png"
            s["write"](raw, im[310:440, 390:720])
            records[i] = dict(us=ts[i], sha=s["sha"](raw), data={}, base=i in base)
            for mode, a in d["views"](im):
                if mode == "native":
                    continue
                p = out / f"{mode}-{i}.png"
                s["write"](p, a)
                paths.append(p)
                info.append((i, mode))
        ocr = await d["WindowsOcrEngine"](out).recognize(
            paths, ("en-US",), d["CancellationContext"]("burst", 300)
        )
        assert not ocr.failed and len(ocr.readings) == len(paths)
        for r in ocr.readings:
            i, m = info[r.index]
            text = "".join(x["text"] for x in asdict(r)["lines"]).replace(" ", "")
            value = int(text) if re.fullmatch("[0-9]{4}", text) else None
            records[i]["data"][m] = dict(sha=s["sha"](paths[r.index]), text=text, value=value)
        for i in ids:
            records[i]["value"] = choose(x["value"] for x in records[i]["data"].values())

    await batch(base)
    anchors = [i for i in base if records[i]["value"] is not None]
    print("anchors", sorted(anchors), flush=True)
    extra = {i for i, t in enumerate(ts) if any(abs(t - ts[j]) <= 500000 for j in anchors)} - base
    await batch(extra)
    s["s"]["lib"]["save"](out / "burst.json", dict(schemaVersion=1, source=KEY, records=records))
    print(
        len(records),
        [
            (i, x["value"])
            for i, x in records.items()
            if x["value"] is not None and not 302 <= i <= 326
        ],
    )
    print(
        "exceptions",
        [
            (i, records.get(i, {}).get("value"))
            for i, v in enumerate(d["DAMAGE"], 302)
            if records.get(i, {}).get("value") != v
        ],
    )


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1])))
