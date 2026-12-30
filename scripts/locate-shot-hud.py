"""V03 offline HUD localization using one OCR-anchored icon. No screen position at lookup."""

import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp
from time import perf_counter

import av
import numpy as np


def script(name):
    return runpy.run_path(str(Path(__file__).with_name(name + ".py")))


lib = script("probe-shot-library")
verified = script("review-shot-drafts")["verified"]
sha = lib["sha"]


def gray(path):
    with av.open(str(path)) as src:
        return pixels(next(src.decode(video=0)))


def pixels(f):
    return f.to_ndarray(format="gray", width=640, height=360).astype(np.float32)


def seed(folder):
    exact = script("score-shot-pickups")["exact_name"]
    p = verified(folder / "bottom.json")
    for i, row in enumerate(p["rows"]):
        for line in row["zh-Hans-CN"]["lines"]:
            if exact(line["text"]):
                word = next(w for w in line["words"] if w["text"].startswith("奇"))
                # Small icon to the left of the first character, in 640 x 360 coordinates.
                return (
                    i,
                    round(word["x"] / 2) - 10,
                    round((word["y"] + word["height"] / 2 + p["box"][1]) / 2),
                )
    raise ValueError("no seed")


def refine(im, x, y):
    # Bound the search around the word. Use contrast in the text, not a fixed HUD coordinate.
    start = max(0, y - 16)
    stop = min(im.shape[0], y + 17)
    area = im[start:stop, x + 10 : x + 42]
    ink = np.maximum(area - 155, 0).sum(axis=1)
    best = int(np.convolve(ink, np.ones(7), mode="valid").argmax())
    return start + best + 3 if ink.any() else y


def template(im, x, y):
    return im[y - 6 : y + 7, x - 6 : x + 7]


def locate(im, patch):
    h, w = patch.shape
    kernel = patch - patch.mean()
    if np.linalg.norm(kernel) < 1:
        raise ValueError("flat seed")
    corr = np.fft.irfft2(np.fft.rfft2(im) * np.conj(np.fft.rfft2(kernel, s=im.shape)), s=im.shape)[
        : im.shape[0] - h + 1, : im.shape[1] - w + 1
    ]

    def windows(a):
        ints = np.pad(a.cumsum(axis=0, dtype=np.float64).cumsum(axis=1), ((1, 0), (1, 0)))
        return ints[h:, w:] - ints[:-h, w:] - ints[h:, :-w] + ints[:-h, :-w]

    var = windows(im * im) - windows(im) ** 2 / (w * h)
    score = corr / (np.linalg.norm(kernel) * np.sqrt(np.maximum(var, 1.0)))
    score[var < 64 * w * h] = 0
    y, x = np.unravel_index(score.argmax(), score.shape)
    return dict(x=int(x + w // 2), y=int(y + h // 2), score=round(float(score[y, x]), 5))


def evidence(folder):
    mf = next(Path("artifacts/test04").glob("runs/aa2e576*/media/media-manifest.json"))
    m = json.loads(mf.read_bytes())
    p = verified(folder / "bottom.json")
    assert sha(mf) == p["manifest"] and m["media"]["sha256"] == p["source"]
    return mf, m


def evaluate(results, truth, seed_i, threshold):
    predicted = {i for i, r in enumerate(results) if r["score"] >= threshold and i != seed_i}
    return dict(
        hit=sorted(predicted & truth),
        extra=sorted(predicted - truth),
        missing=sorted(truth - predicted),
    )


def main(folder):
    out = Path(mkdtemp(dir=folder, prefix="locate-"))
    print(out, flush=True)
    mf, m = evidence(folder)
    index, x, y = seed(folder)
    seed_im = gray(mf.parent / m["images"][index]["path"])
    y = refine(seed_im, x, y)
    patch = template(seed_im, x, y)
    start = perf_counter()
    rows = []
    for f in m["images"]:
        path = mf.parent / f["path"]
        assert sha(path) == f["sha256"]
        rows.append(dict(us=f["sourceUs"], pts=f["pts"], **locate(gray(path), patch)))
    elapsed = perf_counter() - start
    data = verified(folder / "scores.json")
    truth = (set(data["nameFrames"]) | set(map(int, data["targets"]))) - {index}
    arms = {}
    for threshold in [0.65, 0.72, 0.80, 0.90]:
        a = evaluate(rows, truth, index, threshold)
        print(threshold, len(a["hit"]), len(a["extra"]), a["missing"])
        arms[str(threshold)] = a
    print(
        index,
        x,
        y,
        elapsed,
        [(i, rows[i]["x"], rows[i]["y"], rows[i]["score"]) for i in sorted(truth)],
    )
    lib["save"](
        out / "locations.json",
        dict(
            schemaVersion=1,
            source=data["source"],
            manifest=data["manifest"],
            seed=[index, x, y],
            rows=rows,
            arms=arms,
            seconds=elapsed,
        ),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
