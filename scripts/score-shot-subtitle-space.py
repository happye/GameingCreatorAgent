"""Compare unchanged, raised and OCR-directed subtitle lanes on held-out time offsets."""

import re
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("mask-shot-subtitles.py")))
sha, read = s["sha"], s["read"]


def boxes(row):
    boxes = []
    for lang, reading in row["readings"].items():
        for line in reading:
            chars = re.findall(
                r"[\u4e00-\u9fff0-9]" if lang.startswith("zh") else r"[a-zA-Z0-9]", line["text"]
            )
            if len(chars) < (2 if lang.startswith("zh") else 4):
                continue
            for w in line["words"]:
                if w["height"] < 7 or w["width"] < 3:
                    continue
                x, y = w["x"], w["y"]
                boxes.append(
                    (max(0, x), max(0, y), min(960, x + w["width"]), min(540, y + w["height"]))
                )
    return boxes


def overlap(f, regions):
    pixels = f.to_ndarray(format="gray").astype(np.int16)
    glyph = np.abs(pixels - pixels[0, 0]) > 20
    assert glyph.any()
    zone = np.zeros_like(glyph)
    for x, y, r, b in regions:
        zone[y:b, x:r] = True
    return int(np.sum(zone & glyph))


def choose(rows, n, penalty):
    # Minimize occluded sample count, then the area of overlap. Charge for jumping.
    cost = [
        [(r["hits"][k] >= 12) * 1000 + min(500, r["hits"][k]) + k for k in range(3)]
        for r in rows
        if r["role"] == "plan"
    ]
    assert len(cost) == 3 * n
    state = {None: (0, [])}
    for i in range(n):
        new = {}
        for k in range(3):
            add = sum(v[k] for v in cost[i * 3 : i * 3 + 3])
            new[k] = min(
                (value + add + (penalty if prev is not None and prev != k else 0), path + [k])
                for prev, (value, path) in state.items()
            )
        state = new
    return min(state.values())[1]


def summary(rows, lanes):
    result = dict(changes=sum(a != b for a, b in zip(lanes, lanes[1:], strict=False)), lanes=lanes)
    for role in ("plan", "check"):
        hits = [r["hits"][lanes[r["line"] - 1]] for r in rows if r["role"] == role]
        result[role] = dict(count=len(hits), over=sum(h >= 12 for h in hits), pixels=sum(hits))
    return result


def main(folder):
    out = Path(mkdtemp(dir=folder, prefix="measure-"))
    print(out, flush=True)
    for game in ("atom", "town"):
        src = read(folder.parent / (game + ".json"))
        masks = read(folder / (game + ".json"))
        assert src["source"] == masks["source"] == sha(folder.parents[1] / "drafts.json")
        rows = src["rows"]
        for r in rows:
            assert sha(folder.parent / r["file"]) == r["sha"]
            r["boxes"] = boxes(r)
            r["hits"] = []
        by_idx = {r["frame"]: r for r in rows}
        for path in masks["paths"]:
            assert sha(folder / path["file"]) == path["sha"]
            with av.open(str(folder / path["file"])) as video:
                for j, f in enumerate(video.decode(video=0)):
                    if j in by_idx:
                        assert round(f.pts * f.time_base * 30) == j
                        r = by_idx[j]
                        r["hits"].append(overlap(f, r["boxes"]))
        n = len(rows) // 5
        assert [(r["line"], r["slot"]) for r in rows] == [
            (i + 1, j) for i in range(n) for j in range(5)
        ]
        arms = {f"lane{k}": [k] * n for k in range(3)}
        arms.update(local=choose(rows, n, 0), stable=choose(rows, n, 600))
        plans = {k: summary(rows, v) for k, v in arms.items()}
        for k, r in plans.items():
            print(game, k, r["changes"], r["plan"]["over"], r["check"], flush=True)
        s["s"]["lib"]["save"](
            out / (game + ".json"),
            dict(
                schemaVersion=1,
                inputs=[sha(base / (game + ".json")) for base in (folder.parent, folder)],
                plans=plans,
                rows=rows,
            ),
        )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
