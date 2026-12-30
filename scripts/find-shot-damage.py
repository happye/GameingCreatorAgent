"""V03. Full-frame search with one fixed, first-battle DAMAGE template."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import numpy as np

m = runpy.run_path(str(Path(__file__).with_name("check-shot-field-swap.py")))
s = m["s"]


def integral(im, h, w):
    a = np.pad(im.astype(float).cumsum(0).cumsum(1), ((1, 0), (1, 0)))
    return a[h:, w:] + a[:-h, :-w] - a[h:, :-w] - a[:-h, w:]


def prepare(template, shape):
    t = template.astype(float) - template.mean()
    t /= np.linalg.norm(t)
    return np.fft.rfft2(t, s=shape, axes=(0, 1)).conj()


def match(gray, shape, kernel):
    h, w = shape
    total = integral(gray, h, w)
    var = integral(gray**2, h, w) - total**2 / (w * h)
    corr = np.fft.irfft2(np.fft.rfft2(gray) * kernel, s=gray.shape, axes=(0, 1))[
        : var.shape[0], : var.shape[1]
    ]
    corr /= np.sqrt(np.maximum(var, 1.0))
    y, x = np.unravel_index(np.argmax(corr), corr.shape)
    return int(x), int(y), float(corr[y, x])


def run(root, previous=None):
    w = root.parent
    data = s["read"](root / "bind.json")
    assert data["parent"] == s["sha"](w / "fields.json")
    r = {int(i): x for i, x in s["read"](w / "fields.json")["records"].items()}
    folder = w.parent.parent
    key = m["m"]["a"]["b"]["KEY"]
    anchors = [i for i, x in r.items() if 302 <= i <= 326 and x["label"] == "DAMAGE"]
    times = s["read"](folder / (key + ".json"))["times"]
    targets = [i for i in range(len(times)) if not 302 <= i <= 326]
    records = {}
    if previous:
        cached = s["read"](previous / "search.json")
        assert cached["source"] == key and cached["anchors"] == anchors
        assert cached["parent"] == s["sha"](root / "bind.json")
        records = {int(i): x for i, x in cached["records"].items()}
        assert all(x["us"] == times[i] for i, x in records.items())

    def inputs(ids):
        for i, im in s["frames"](folder, key, ids, 960, 540, None):
            yield i, im.mean(2)

    ref = np.median([im[194:207, 207:258] for _, im in inputs(anchors)], axis=0)
    kernel = prepare(ref, (540, 960))
    out = Path(mkdtemp(dir=root, prefix="search-"))
    print(out, flush=True)
    for i, gray in inputs(set(targets) - records.keys()):
        x, y, score = match(gray, ref.shape, kernel)
        records[i] = dict(x=x * 2, y=y * 2, score=score, us=times[i])
    assert set(records) == set(targets)
    s["s"]["lib"]["save"](
        out / "search.json",
        dict(
            schemaVersion=1,
            source=key,
            parent=s["sha"](root / "bind.json"),
            records=records,
            anchors=anchors,
        ),
    )
    refs = [int(i) for g in data["references"].values() for i in g if int(i) > 326]
    for group in [refs, data["absent"], [int(i) for i in data["plans"]["1000"] if int(i) > 326]]:
        print(
            len(group),
            min(records[i]["score"] for i in group),
            max(records[i]["score"] for i in group),
        )
        for t in (0.3, 0.4, 0.5, 0.6):
            picks = [records[i] for i in group if records[i]["score"] >= t]
            print(
                t,
                len(picks),
                sum(x["x"] == 414 and x["y"] == 388 for x in picks),
                sum(abs(x["x"] - 414) <= 4 and abs(x["y"] - 388) <= 4 for x in picks),
            )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
