"""Inspect paired game text crops in the no-caption control and three subtitle exports."""

import asyncio
import runpy
import sys
from fractions import Fraction
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

m = runpy.run_path(str(Path(__file__).with_name("read-shot-subtitle-space.py")))
read, sha = m["read"], m["sha"]
norm = runpy.run_path(str(Path(__file__).with_name("score-shot-subtitle-exports.py")))["clean"]


def regions(words):
    groups = []
    for i, w in sorted(enumerate(words), key=lambda x: x[1]["x"]):
        x, y = w["x"], w["y"]
        a, b = x + w["width"], y + w["height"]
        for g in groups:
            left, t, r, d = g["box"]
            if x - r <= 35 and min(b, d) - max(y, t) >= 0.5 * min(d - t, b - y):
                g["box"] = [min(x, left), min(t, y), max(a, r), max(b, d)]
                g["ids"].append(i)
                break
        else:
            groups.append(dict(box=[x, y, a, b], ids=[i]))
    return groups


def pixels(path):
    with av.open(str(path)) as src:
        return next(src.decode(video=0)).to_ndarray(format="gray")


def write(img, path):
    src = av.VideoFrame.from_ndarray(np.ascontiguousarray(img), format="gray")
    dst = src.reformat(width=img.shape[1] * 3, height=img.shape[0] * 3, format="gray")
    enc = av.CodecContext.create("png", "w")
    enc.width, enc.height = dst.width, dst.height
    enc.pix_fmt = "gray"
    enc.time_base = Fraction(1, 30)
    path.write_bytes(bytes(enc.encode(dst)[0]))


async def main(root):
    report = read(root / "retention.json")
    out = Path(mkdtemp(dir=root, prefix="strip-"))
    print(out, flush=True)
    paths = []
    links = []
    groups = []
    for game, entry in report["results"].items():
        table = {}
        for key, digest in entry["sources"].items():
            p = root / f"{game}-{key}.json"
            assert sha(p) == digest
            table[key] = {r["frame"]: r for r in read(p)["rows"]}
        for row in entry["rows"]:
            if not row["known"]:
                continue
            images = {}
            for key, data in table.items():
                f = data[row["frame"]]
                assert sha(root / f["file"]) == f["sha"]
                images[key] = pixels(root / f["file"])
            for g in regions(row["known"]):
                x, y, a, b = g["box"]
                ref = images["control"][y:b, x:a].astype(float)
                g.update(
                    game=game,
                    frame=row["frame"],
                    line=row["line"],
                    text="".join(row["known"][j]["text"] for j in g["ids"]),
                    variants={},
                )
                for key, img in images.items():
                    diff = np.abs(img[y:b, x:a].astype(float) - ref)
                    patch = img[max(0, y - 5) : b + 5, max(0, x - 5) : a + 5]
                    path = out / f"{len(groups)}-{key}.png"
                    write(patch, path)
                    paths.append(path)
                    record = dict(
                        image=path.name,
                        sha=sha(path),
                        mae=float(diff.mean()),
                        changed=float((diff > 32).mean()),
                        lost=len(set(g["ids"]) & set(row["readings"][key]["lost"])),
                    )
                    g["variants"][key] = record
                    links.append(record)
                groups.append(g)
    engine = m["WindowsOcrEngine"](out)
    for start in range(0, len(paths), 100):
        chunk = paths[start : start + 100]
        result = await engine.recognize(
            chunk, ("zh-Hans-CN",), m["CancellationContext"]("strip", 180)
        )
        assert not result.failed and sorted(x.index for x in result.readings) == list(
            range(len(chunk))
        )
        for r in result.readings:
            links[start + r.index]["text"] = "".join(
                norm(line.text).replace(" ", "") for line in r.lines
            )
    for key in ("lane0", "local", "stable"):
        failed = [g for g in groups if g["variants"][key]["lost"]]
        print(key, len(groups), len(failed), [round(g["variants"][key]["mae"], 2) for g in failed])
        if key == "local":
            for g in failed:
                print(
                    g["game"],
                    g["line"],
                    g["text"],
                    g["variants"]["control"]["text"],
                    g["variants"][key]["text"],
                )
    m["s"]["lib"]["save"](
        out / "strips.json",
        dict(schemaVersion=1, input=sha(root / "retention.json"), groups=groups),
    )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
