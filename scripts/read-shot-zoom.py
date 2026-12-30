"""Read the re-encoded pixels at projected source coordinates, padding only outside the picture."""

import asyncio
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

t = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))
read = t["verified"]
sha = t["sha"]


def restore(frame, crop):
    x, y, w, h = crop
    if not (0 <= x <= 1280 - w and 0 <= y <= 720 - h):
        raise ValueError("crop")
    full = np.zeros((720, 1280), dtype=np.uint8)
    full[y : y + h, x : x + w] = frame.to_ndarray(width=w, height=h, format="gray")
    return av.VideoFrame.from_ndarray(full, format="gray")


async def main(root):
    trial = read(root / "trials.json")
    loc = read(root.parent / "locations.json")
    assert trial["input"] == sha(root.parent / "locations.json")
    out = Path(mkdtemp(dir=root, prefix="read-"))
    print(out, flush=True)
    paths = []
    targets = []
    rows = []
    for case in trial["results"]:
        for key, item in case["versions"].items():
            path = Path(item["file"])
            assert sha(path) == item["sha"]
            selected = {
                round((loc["rows"][i]["pts"] - case["start"]) / 3000): i for i in case["window"]
            }
            found = set()
            with av.open(str(path)) as src:
                for j, f in enumerate(src.decode(video=0)):
                    assert f.pts * f.time_base * 30 == j
                    if j not in selected:
                        continue
                    i = selected[j]
                    found.add(i)
                    pos = loc["rows"][i]
                    restored = restore(f, item["crop"])
                    row = dict(
                        first=case["first"], version=key, frame=j, index=i, ocr={}, images={}
                    )
                    rows.append(row)
                    for label, img in t["crops"](restored, pos["x"], pos["y"]).items():
                        p = out / f"{key}-{i}-{label}.jpg"
                        t["write"](img, p)
                        paths.append(p)
                        row["images"][label] = dict(path=p.name, sha=sha(p))
                        targets.append((row, label))
                assert j == 65 and found == set(case["window"])
    engine = t["WindowsOcrEngine"](out)
    for start in range(0, len(paths), 140):
        chunk = paths[start : start + 140]
        result = await engine.recognize(
            chunk, ("en-US", "zh-Hans-CN"), t["CancellationContext"]("zoom", 300)
        )
        assert not result.failed and len(result.readings) == 2 * len(chunk)
        for r in result.readings:
            row, label = targets[start + r.index]
            row["ocr"].setdefault(label, {})[r.language] = [line.text for line in r.lines]
    for row in rows:
        row["name"] = any(t["score"]["exact_name"](x) for x in row["ocr"]["line"]["zh-Hans-CN"])
        for side in ("left", "right"):
            row[side] = t["score"]["single"](
                [
                    x.strip()
                    for k, v in row["ocr"].items()
                    if k.startswith(side)
                    for x in v["en-US"]
                    if len(x.strip()) == 2 and x.strip().isascii() and x.strip().isdigit()
                ]
            )
    for key in ("plain", "strong", "auto"):
        matches = [r for r in rows if r["version"] == key]
        print(
            key,
            [r["index"] for r in matches if r["name"]],
            [(r["index"], r["left"], r["right"]) for r in matches if r["left"] or r["right"]],
        )
    t["lib"]["save"](
        out / "reading.json", dict(schemaVersion=1, source=sha(root / "trials.json"), rows=rows)
    )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
