"""T01. Pair COMBO and DAMAGE from one located HUD frame, never across a cut."""

import asyncio
import re
import runpy
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

m = runpy.run_path(str(Path(__file__).with_name("read-shot-located-damage.py")))
s, d = m["s"], m["d"]


def variants(im, x, y, layout):
    if layout == "digits":
        yield from d["number_views"](im[y : y + 60, x : x + 100])
        return
    if layout == "both":
        raw = im[y : y + 106, x - 170 : x + 100]
    left = im[y : y + 60, x - 170 : x - 36]
    right = im[y : y + 60, x : x + 100]
    if layout != "both":
        raw = im[y : y + 60, x - 170 : x + 100] if layout == "row" else np.hstack([left, right])
    for scale in [1, 2]:
        rgb = av.VideoFrame.from_ndarray(np.ascontiguousarray(raw), format="rgb24").to_ndarray(
            width=raw.shape[1] * scale, height=raw.shape[0] * scale, format="rgb24"
        )
        yield f"rgb{scale}", rgb
        yield f"ink{scale}", np.repeat((255 - rgb.min(2))[:, :, None], 3, axis=2)


async def run(root, layout="digits", language="en-US"):
    assert layout in ("digits", "row", "close", "both")
    data = s["read"](root / "numbers.json")
    loc = s["read"](root.parent / "search.json")
    assert data["parent"] == s["sha"](root.parent / "search.json")
    out = Path(mkdtemp(dir=root, prefix="combo-"))
    print(out, flush=True)
    targets = [int(i) for i, x in data["records"].items() if x["value"] is not None]
    paths = []
    keys = []
    rows = {}
    for i, im in s["frames"](root.parent.parents[3], loc["source"], targets, 1920, 1080, None):
        anchor = loc["records"][str(i)]
        x, y = anchor["x"] + 170, anchor["y"] - 66
        rows[i] = dict(
            us=anchor["us"], damage=data["records"][str(i)]["value"], box=[x, y, 100, 60], data={}
        )
        for mode, img in variants(im, x, y, layout):
            if mode == "native":
                continue
            p = out / f"{mode}-{i}.png"
            s["write"](p, img)
            paths.append(p)
            keys.append((i, mode))
    result = await d["WindowsOcrEngine"](out).recognize(
        paths, (language,), d["CancellationContext"]("combo", 300)
    )
    assert not result.failed and len(result.readings) == len(paths)
    for r in result.readings:
        i, mode = keys[r.index]
        text = "".join(x["text"] for x in asdict(r)["lines"]).replace(" ", "").upper()
        reading = asdict(r)
        if layout == "both":
            text = "".join(
                w["text"].upper()
                for line in reading["lines"]
                for w in line["words"]
                if (w["y"] + w["height"] / 2) < reading["height"] * 0.56
                and (
                    (
                        w["x"] + w["width"] / 2 < reading["width"] * 0.55
                        and w["text"].upper() == "COMBO"
                    )
                    or w["x"] >= reading["width"] * 0.60
                )
            )
        rows[i]["data"][mode] = dict(text=text, sha=s["sha"](paths[r.index]), reading=reading)
    for x in rows.values():
        values = [
            int(z["text"].removeprefix("COMBO"))
            for z in x["data"].values()
            if re.fullmatch(("" if layout == "digits" else "COMBO") + "[1-9][0-9]?", z["text"])
        ]
        x["combo"] = m["b"]["choose"](values) if len(values) >= 2 else None
    print("paired", sum(x["combo"] is not None for x in rows.values()))
    print([(i, x["combo"], x["damage"]) for i, x in rows.items() if x["damage"] in [4914, 9782]])
    s["s"]["lib"]["save"](
        out / "pairs.json",
        dict(
            schemaVersion=1,
            layout=layout,
            language=language,
            parent=s["sha"](root / "numbers.json"),
            rows=rows,
        ),
    )


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1]), *sys.argv[2:]))
