"""V03. Reuse four-view OCR; expand around additional three-digit triggers and read row label."""

import asyncio
import re
import runpy
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp

import av

b = runpy.run_path(str(Path(__file__).with_name("read-shot-burst.py")))
s = b["s"]


def parse(x, n=1):
    v = [int(i["text"]) for i in x["data"].values() if re.fullmatch("[0-9]{3,4}", i["text"])]
    return b["choose"](v) if len(v) >= n else None


async def run(root):
    source = s["read"](root / "burst.json")
    assert source["source"] == b["KEY"]
    records = {int(k): x for k, x in source["records"].items()}
    ts = s["read"](root.parent / (b["KEY"] + ".json"))["times"]
    base = {i for i, x in records.items() if x["base"]}
    anchors = [i for i in base if parse(records[i]) is not None]
    out = Path(mkdtemp(dir=root, prefix="fields-"))
    print(out, anchors, flush=True)
    extra = {
        i for i, t in enumerate(ts) if any(abs(t - ts[j]) <= 500000 for j in anchors)
    } - records.keys()
    await b["batch"](extra, records, out, ts, base, root.parent)
    paths = []
    ids = sorted(records)
    for i in ids:
        x = records[i]
        p = (out if i in extra else root) / f"{i}.png"
        assert x["us"] == ts[i] and s["sha"](p) == x["sha"]
        with av.open(str(p)) as file:
            im = next(file.decode(video=0)).to_ndarray(format="rgb24")[75:108, 15:138].copy()
        im = av.VideoFrame.from_ndarray(im, format="rgb24").to_ndarray(
            width=369, height=99, format="rgb24"
        )
        path = out / f"label-{i}.png"
        s["write"](path, im)
        paths.append(path)
        x["extra"] = i in extra
        x["strict"] = parse(x, 2)
    ocr = await b["d"]["WindowsOcrEngine"](out).recognize(
        paths, ("en-US",), b["d"]["CancellationContext"]("fields", 300)
    )
    assert not ocr.failed and len(ocr.readings) == len(paths)
    for r in ocr.readings:
        x = records[ids[r.index]]
        x["label"] = "".join(t["text"] for t in asdict(r)["lines"]).replace(" ", "").upper()
        x["labelSha"] = s["sha"](paths[r.index])
    s["s"]["lib"]["save"](
        out / "fields.json",
        dict(schemaVersion=1, parent=s["sha"](root / "burst.json"), records=records),
    )
    print(len(ids), len(extra), sum(x["label"] == "DAMAGE" for x in records.values()))
    print([(i, records[i]["strict"], records[i]["label"]) for i in sorted(anchors)])


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1])))
