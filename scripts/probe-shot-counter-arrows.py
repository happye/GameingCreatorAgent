"""Read arrows from actual rendered frames without exposing times, roles or values."""

import json
import random
import re
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

study = runpy.run_path(str(Path(__file__).with_name("compare-shot-local-fields.py")))
r = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))
read, sha = r["verified"], r["sha"]
PROMPT = "每图独立抄录游戏计数箭头左侧和右侧的整数。物品名旁的数量不属于箭头。没有箭头时两项均写 null，数字看不清则该项写 null。禁止推算或根据其他图填空。只输出 JSON 数组，按图片顺序每图一个对象，只有 id、left、right 三个键，id 是图号字符串。"


def parse(text, ids, *, normalize=False):
    try:
        data = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text))
    except ValueError:
        return None
    if type(data) is not list or len(data) != len(ids):
        return None
    for j, x in enumerate(data):
        if type(x) is not dict or set(x) != {"id", "left", "right"} or x["id"] != f"f{j}":
            return None
        if normalize:
            for k in ("left", "right"):
                if isinstance(x[k], str) and re.fullmatch(r"0|[1-9][0-9]*", x[k]):
                    x[k] = int(x[k])
        if any(v is not None and type(v) is not int for v in (x["left"], x["right"])):
            return None
    return data


def prepare(root, folder, *, partial=False):
    video = root / "normal" / "video.mp4"
    audit = read(folder / "readback.json")
    assert sha(video) == audit["inputs"]["normal"]
    rows = audit["rows"]
    frames = (
        list(range(96, 120))
        + [10, 16, 21, 71, 76, 81, 125, 130, 188, 193, 247, 252]
        + [40, 47, 52, 156, 159, 162, 165, 168, 171, 174, 153, 154]
    )
    if partial:
        frames = [31, 94, 95, 144, 204, 271, 38, 147, 149, 208, 210, 277]
    random.Random(73).shuffle(frames)
    out = Path(mkdtemp(dir=root, prefix="arrows-"))
    print(out, flush=True)
    items = {}
    with av.open(str(video)) as src:
        for i, f in enumerate(src.decode(video=0)):
            if i not in frames:
                continue
            row = rows[i]
            assert row["score"] >= 0.9 and i == row["frame"] == f.pts * f.time_base * 30
            x, y = row["x"] * 2, row["y"] * 2
            image = f.to_ndarray(format="rgb24")
            roi = np.ascontiguousarray(image[y - 20 : y + 30, x - 24 : x + 156])
            assert roi.shape == (50, 180, 3)
            j = frames.index(i)
            images = {}
            for mode, patch in [
                ("native", roi),
                (
                    "large",
                    av.VideoFrame.from_ndarray(roi, format="rgb24").to_ndarray(
                        width=540, height=150, format="rgb24"
                    ),
                ),
            ]:
                path = out / f"{mode}-{j}.png"
                study["s"]["write"](path, patch)
                images[mode] = sha(path)
            items[j] = dict(images=images, absent=None)
    assert len(items) == len(frames)
    r["lib"]["save"](
        out / "inputs.json",
        dict(
            schemaVersion=1, frames=items, video=sha(video), readback=sha(folder / "readback.json")
        ),
    )
    r["lib"]["save"](
        out / "mapping.json", dict(schemaVersion=1, input=sha(out / "inputs.json"), frames=frames)
    )
    return out


def run(root, order="forward", batch=6, forms="native,large", size="4b"):
    read(root / "inputs.json")
    study["run"](root, size, forms, int(batch), 48, order, instruction=PROMPT, parser=parse)


if __name__ == "__main__":
    if sys.argv[1] == "prepare":
        run(prepare(*map(Path, sys.argv[2:])))
    elif sys.argv[1] == "partial":
        print(prepare(*map(Path, sys.argv[2:]), partial=True))
    else:
        run(Path(sys.argv[1]), *sys.argv[2:])
