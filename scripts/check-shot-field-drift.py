"""V03. Fixed cross-battle template, precision at displaced row coordinates and lower scales."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

m = runpy.run_path(str(Path(__file__).with_name("check-shot-field-swap.py")))
s = m["s"]


def resize(im, w, h):
    return av.VideoFrame.from_ndarray(im, format="rgb24").to_ndarray(
        width=w, height=h, format="rgb24"
    )


def offsets(im, y, template):
    # Seven pixels across covers the registered crop and an error up to 3 px.
    return np.array(
        [
            [
                float(m["signature"](im[y + dy : y + dy + 25, 24 + dx : 125 + dx]) @ template)
                for dx in range(-3, 4)
            ]
            for dy in range(-3, 4)
        ]
    )


def run(root):
    w = root.parent
    source = s["read"](root / "bind.json")
    assert source["parent"] == s["sha"](w / "fields.json")
    r = {int(i): x for i, x in s["read"](w / "fields.json")["records"].items()}

    def load(i):
        path = (w if r[i]["extra"] else w.parent) / f"{i}.png"
        assert s["sha"](path) == r[i]["sha"]
        with av.open(str(path)) as f:
            return next(f.decode(video=0)).to_ndarray(format="rgb24")

    anchors = [i for i, x in r.items() if 302 <= i <= 326 and x["label"] == "DAMAGE"]
    template = np.median([m["signature"](load(i)[78:103, 24:125]) for i in anchors], axis=0)
    template /= np.linalg.norm(template)
    cases = [int(i) for i in source["plans"]["1000"] if int(i) > 326]
    out = Path(mkdtemp(dir=root, prefix="drift-"))
    records = {}
    for width in [1920, 1280, 960, 640]:
        group = records[width] = {}
        for i in [*cases, *source["absent"]]:
            im = load(i)
            if width != 1920:
                im = resize(
                    resize(im, round(330 * width / 1920), round(130 * width / 1920)), 330, 130
                )
            group[i] = dict(
                row=offsets(im, 78, template).tolist(), other=offsets(im, 33, template).tolist()
            )
        for mode, ids in [("row", cases), ("other", cases), ("row", source["absent"])]:
            a = np.array([group[i][mode] for i in ids])
            print(
                width,
                mode,
                len(ids),
                *[int((a[:, 3, x] >= 0.2).sum()) for x in (3, 4, 5, 6)],
                int((a.max((1, 2)) >= 0.2).sum()),
                round(float(a.max()), 3),
            )
    s["s"]["lib"]["save"](
        out / "drift.json",
        dict(
            schemaVersion=1,
            parent=s["sha"](root / "bind.json"),
            anchors=anchors,
            cases=cases,
            records=records,
        ),
    )
    print(out)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
