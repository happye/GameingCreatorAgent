"""Find brief local changes between ordinary samples. Source PTS, no label input."""

import argparse
import runpy
from collections import deque
from pathlib import Path

import av
import numpy as np

lib = runpy.run_path(str(Path(__file__).with_name("index-shot-evidence.py")))


def score(left, peak, right):
    # A brief change must differ from both neighbours, which should resemble each other.
    residual = np.minimum(abs(peak - left), abs(peak - right)) - abs(left - right)
    blocks = np.maximum(residual, 0).reshape(9, 10, 16, 10).mean(axis=(1, 3))
    y, x = np.unravel_index(blocks.argmax(), blocks.shape)
    return float(blocks[y, x]), int(x), int(y)


def scan(path):
    samples = deque()
    candidates = []
    with av.open(str(path)) as stream:
        stream.streams.video[0].thread_type = "AUTO"
        for frame in stream.decode(video=0):
            if frame.pts is None:
                continue
            t = round(frame.pts * frame.time_base * 1000000)
            a = frame.reformat(width=160, height=90, format="gray").to_ndarray().astype(np.int16)
            samples.append((t, a))
            while samples and t - samples[0][0] > 450000:
                samples.popleft()
            if t - samples[0][0] < 380000:
                continue
            at, mid = samples[len(samples) // 2]
            if mid.mean() < 18 or mid.mean() > 237:
                continue
            value, x, y = score(samples[0][1], mid, a)
            candidates.append(dict(us=at, score=round(value, 2), tile=[x, y]))
    selected = []
    for row in sorted(candidates, key=lambda r: -r["score"]):
        if all(abs(row["us"] - s["us"]) >= 750000 for s in selected):
            selected.append(row)
        if len(selected) == 8:
            break
    return sorted(selected, key=lambda r: r["us"])


def classify(path, folder, samples, settings, labels):
    args = lib["runner"](settings)
    record = lib["read_verified"](samples)
    if record["source"] != lib["digest"](path):
        raise ValueError("Source mismatch")
    output = folder / "classification"
    output.mkdir(exist_ok=False)
    times = [r["us"] for r in record["rows"]]
    frames = lib["frames"](path, output, 120, [(t, t + 1) for t in times])
    if [r["us"] for r in frames] != times:
        raise ValueError("Source clock changed")
    for i in range(0, len(frames), 4):
        lib["infer"](args, frames[i : i + 4], labels, output, f"burst-{i}")
    lib["save"](
        output / "result.json",
        dict(
            schemaVersion=1, source=record["source"], labels=labels, rows=frames, settings=settings
        ),
    )


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("out", type=Path)
    p.add_argument("videos", nargs="+", type=Path)
    p.add_argument(
        "--classify", type=Path, help="Use the model settings to classify existing samples"
    )
    p.add_argument("--labels")
    opts = p.parse_args()
    if opts.classify:
        import json

        settings = json.loads(opts.classify.read_bytes())["settings"]
        for path in opts.videos:
            folder = opts.out / lib["digest"](path)[:12]
            classify(path, folder, folder / "samples.json", settings, opts.labels.split(","))
        return
    opts.out.mkdir(exist_ok=False)
    for path in opts.videos:
        sha = lib["digest"](path)
        folder = opts.out / sha[:12]
        folder.mkdir()
        rows = scan(path)
        # Use a second decode to capture the original PTS and nearby context.
        targets = {r["us"] + dt for r in rows for dt in (-180000, 0, 180000)}
        imgs = {}
        with av.open(str(path)) as stream:
            stream.streams.video[0].thread_type = "AUTO"
            for f in stream.decode(video=0):
                if f.pts is None:
                    continue
                us = round(f.pts * f.time_base * 1000000)
                for t in [x for x in targets if x <= us]:
                    imgs[t] = (us, f.reformat(width=320, height=180, format="rgb24").to_ndarray())
                    targets.remove(t)
        sheets = []
        for r in rows:
            parts = [imgs[r["us"] + dt] for dt in (-180000, 0, 180000)]
            r["times"] = [u for u, _ in parts]
            sheets.append(np.hstack([img for _, img in parts]))
        if sheets:
            runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))["write"](
                folder / "review.png", np.vstack(sheets)
            )
        lib["save"](
            folder / "samples.json", dict(schemaVersion=1, source=sha, name=path.name, rows=rows)
        )
        print(path.name, sha[:12], len(rows), flush=True)


if __name__ == "__main__":
    main()
