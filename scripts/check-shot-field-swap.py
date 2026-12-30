"""V03. Real wrong-row controls plus simulated field replacement, no edits to original media."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

m = runpy.run_path(str(Path(__file__).with_name("bind-shot-damage.py")))
s = m["s"]


def signature(rgb):
    a = rgb.astype(float).mean(2)
    # Suppress smooth background colour changes.
    v = np.hstack([np.diff(a, axis=1).ravel(), np.diff(a, axis=0).ravel()])
    return v / max(1, np.linalg.norm(v))


def run(root):
    data = s["read"](root / "bind.json")
    w = root.parent
    assert data["parent"] == s["sha"](w / "fields.json")
    r = {int(i): x for i, x in s["read"](w / "fields.json")["records"].items()}
    src = s["read"](w.parent.parent / (m["a"]["b"]["KEY"] + ".json"))
    refs = {int(i): v for g in data["references"].values() for i, v in g.items()}
    kept = {int(i): j for i, j in data["plans"]["1000"].items()}
    assert kept.keys() <= refs.keys()
    sig = {}
    for i, x in r.items():
        path = (w if x["extra"] else w.parent) / f"{i}.png"
        assert s["sha"](path) == x["sha"]
        with av.open(str(path)) as f:
            a = next(f.decode(video=0)).to_ndarray(format="rgb24")
        sig[i] = [signature(a[y : y + 25, 24:125]) for y in [78, 33]]
    # Use an OCR-confirmed anchor in a different clip region, never the tested frame.
    samples = {}
    for i in [*refs, *data["absent"]]:
        peers = [
            j
            for j, x in r.items()
            if x["label"] == "DAMAGE" and abs(x["us"] - r[i]["us"]) > 3000000
        ]
        template = np.median([sig[j][0] for j in peers], axis=0)
        template /= np.linalg.norm(template)
        samples[i] = dict(
            row=float(template @ sig[i][0]), other=float(template @ sig[i][1]), anchors=len(peers)
        )
    for t in (0.1, 0.2, 0.3, 0.4, 0.5):
        print(
            t,
            *[
                sum(samples[i][mode] >= t for i in ids)
                for ids, mode in [
                    (refs, "row"),
                    (kept, "row"),
                    (refs, "other"),
                    (kept, "other"),
                    (data["absent"], "row"),
                ]
            ],
        )
    # Simulate an unannounced switch at every retained reading. Remove its positive
    # OCR label, allow adjacent original labels to remain, keep its number unchanged.
    borrowed = {}
    for i in kept:
        shifted = {**r, i: {**r[i], "label": "COMBO"}}
        j = m["bind"](shifted, src["edges"], 1000000).get(i)
        if j is not None:
            borrowed[i] = j
    print(
        "borrowed",
        len(borrowed),
        "correct",
        len(kept),
        "max wrong",
        max(samples[i]["other"] for i in refs),
    )
    out = Path(mkdtemp(dir=root, prefix="swap-"))
    s["s"]["lib"]["save"](
        out / "swap.json",
        dict(
            schemaVersion=1, parent=s["sha"](root / "bind.json"), samples=samples, borrowed=borrowed
        ),
    )
    print(out)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
