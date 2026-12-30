"""Compare Windows OCR wall time and exact text after staging possible rejections."""

import asyncio
import runpy
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp
from time import perf_counter

e = runpy.run_path(str(Path(__file__).with_name("check-shot-ocr-stop.py")))
s = e["s"]
d = e["m"]["b"]["d"]


async def run(root):
    counts = s["read"](root / "counts.json")
    assert counts["parent"] == s["sha"](root.parent / "plans.json")
    folder = root.parents[1]
    plan = s["read"](root.parent / "plans.json")
    assert plan["parent"] == s["sha"](folder / "numbers.json")
    rows = s["read"](folder / "numbers.json")["records"]
    order = counts["order"]
    paths = {}
    for i in plan["pool"]:
        for mode in order:
            path = folder / f"{mode}-{i}.png"
            assert s["sha"](path) == rows[str(i)]["data"][mode]["sha"]
            paths[i, mode] = path
    out = Path(mkdtemp(dir=root, prefix="timing-"))
    print(out, flush=True)
    history = []
    for stages in [(4,), (2, 3, 4), (3, 4), (3, 4), (2, 3, 4), (4,)]:
        data = {i: {} for i in plan["pool"]}
        last = 0
        batches = []
        start = perf_counter()
        for end in stages:
            keys = [
                (i, mode)
                for i, x in data.items()
                if not last
                or e["evaluate"]({**dict.fromkeys(order, {"text": ""}), **x}, order)[1] > last
                for mode in order[last:end]
            ]
            result = await d["WindowsOcrEngine"](out).recognize(
                [paths[k] for k in keys], ("en-US",), d["CancellationContext"]("stop", 300)
            )
            assert not result.failed and len(result.readings) == len(keys)
            for row in result.readings:
                i, mode = keys[row.index]
                data[i][mode] = dict(
                    text="".join(x["text"] for x in asdict(row)["lines"]).replace(" ", "")
                )
            batches.append(len(keys))
            last = end
        elapsed = perf_counter() - start
        diff = [i for i, x in data.items() if e["evaluate"](x, order)[0] != rows[str(i)]["value"]]
        assert all(
            x[mode]["text"] == rows[str(i)]["data"][mode]["text"]
            for i, x in data.items()
            for mode in x
        )
        history.append(dict(stages=stages, seconds=elapsed, batches=batches, differences=diff))
        print(stages, batches, round(elapsed, 2), diff, flush=True)
        s["s"]["lib"]["save"](
            out / f"round-{len(history)}.json",
            dict(schemaVersion=1, parent=s["sha"](root / "counts.json"), runs=history),
        )


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1])))
