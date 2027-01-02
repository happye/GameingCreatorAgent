"""Locate COMBO / DAMAGE panels directly from footage without a template or reference times."""

import argparse
import asyncio
import runpy
from dataclasses import asdict
from fractions import Fraction
from pathlib import Path

import av

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

lib = runpy.run_path(str(Path(__file__).with_name("index-shot-evidence.py")))
study = runpy.run_path(str(Path(__file__).with_name("compare-shot-local-fields.py")))


async def scan(path, out):
    out.mkdir(exist_ok=False)
    files = []
    times = []
    with av.open(str(path)) as media:
        stream = media.streams.video[0]
        stream.thread_type = "AUTO"
        enc = av.CodecContext.create("mjpeg", "w")
        enc.width, enc.height, enc.pix_fmt = 1920, 1080, "yuvj420p"
        enc.time_base = Fraction(1, 30)
        origin = media.start_time or 0
        for f in media.decode(stream):
            if f.pts is None:
                continue
            us = int(f.pts * f.time_base * 1000000) - origin
            if times and us - times[-1] < 245000:
                continue
            img = f.reformat(width=1920, height=1080, format=enc.pix_fmt)
            img.time_base = enc.time_base
            img.pts = len(files)
            file = out / f"frame-{len(files)}.jpg"
            file.write_bytes(bytes(enc.encode(img)[0]))
            files.append(file)
            times.append(us)
    batch = await WindowsOcrEngine(out).recognize(
        files, ("en-US",), CancellationContext("hud", 600)
    )
    if batch.failed or len(batch.readings) != len(files):
        raise ValueError("Incomplete OCR scan")
    rows = [
        dict(
            index=r.index,
            us=times[r.index],
            sha=lib["digest"](files[r.index]),
            lines=[asdict(line) for line in r.lines],
        )
        for r in batch.readings
    ]
    lib["save"](
        out / "ocr.json",
        dict(schemaVersion=1, source=lib["digest"](path), originUs=origin, rows=rows),
    )
    print(len(rows), "frames")


def anchors(rows):
    hits = []
    for row in rows:
        words = [
            w
            for line in row["lines"]
            for w in line["words"]
            if w["text"].upper() in ("COMBO", "DAMAGE")
        ]
        if not words:
            continue
        word = max(words, key=lambda w: w["width"])
        combo = word["text"].upper() == "COMBO"
        scale = word["width"] / (122 if combo else 91)
        if not 0.5 <= scale <= 2:
            continue
        x = round(word["x"] - scale * 24)
        y = round(word["y"] - scale * (32 if combo else 82))
        box = [x, y, x + round(354 * scale), y + round(144 * scale)]
        if x >= 0 and y >= 0 and box[2] <= 1920 and box[3] <= 1080:
            hits.append((row["us"], box))
    return hits


def prepare(path, out):
    import numpy as np

    ocr = lib["read_verified"](out / "ocr.json")
    if lib["digest"](path) != ocr["source"]:
        raise ValueError("Recording changed")
    hits = anchors(ocr["rows"])
    frames = {}
    last = None
    with av.open(str(path)) as media:
        stream = media.streams.video[0]
        stream.thread_type = "AUTO"
        for f in media.decode(stream):
            if f.pts is None or not hits:
                continue
            us = int(f.pts * f.time_base * 1000000) - ocr["originUs"]
            if last is not None and us - last < 120000:
                continue
            anchor, box = min(hits, key=lambda h: abs(h[0] - us))
            if abs(anchor - us) > 400000:
                continue
            last = us
            x, y, u, v = box
            crop = np.ascontiguousarray(
                f.to_ndarray(width=1920, height=1080, format="rgb24")[y:v, x:u]
            )
            frames[str(us)] = save_views(out, us, crop, box, anchor)
    study["s"]["s"]["lib"]["save"](
        out / "inputs.json",
        dict(
            schemaVersion=1,
            source=ocr["source"],
            frames=frames,
            ocr=lib["digest"](out / "ocr.json"),
        ),
    )
    print(len(hits), len(frames), flush=True)
    return frames


def save_views(out, us, crop, box, anchor):
    large = av.VideoFrame.from_ndarray(crop, format="rgb24").to_ndarray(
        width=708, height=288, format="rgb24"
    )
    images = {}
    for key, pic in [("crop", crop), ("large", large)]:
        p = out / f"{key}-{us}.png"
        study["s"]["write"](p, pic)
        images[key] = lib["digest"](p)
    return dict(images=images, box=box, anchor=anchor, absent=None)


def refine(path, source, out):
    """Probe the first adjacent source frame on each side of isolated pairs."""
    import numpy as np

    data = lib["read_verified"](source / "index.json")
    if lib["digest"](path) != data["sources"][0]["sha"]:
        raise ValueError("Recording changed")
    out.mkdir(exist_ok=False)
    stable = {r["us"] for group in stable_groups(data["rows"]) for r in group}
    singles = {
        r["us"]: r["box"]
        for r in data["rows"]
        if r["crop"] and r["crop"] == r["large"] and r["us"] not in stable
    }
    frames = {}
    with av.open(str(path)) as media:
        stream = media.streams.video[0]
        stream.thread_type = "AUTO"
        prior = None
        for f in media.decode(stream):
            if f.pts is None:
                continue
            us = int(f.pts * f.time_base * 1000000) - (media.start_time or 0)
            if prior:
                t, prev = prior
                for anchor, key, pic in [(t, us, f), (us, t, prev)]:
                    if anchor not in singles or us - t > 100000:
                        continue
                    x, y, u, v = singles[anchor]
                    crop = np.ascontiguousarray(
                        pic.to_ndarray(width=1920, height=1080, format="rgb24")[y:v, x:u]
                    )
                    frames[str(key)] = save_views(out, key, crop, singles[anchor], anchor)
            prior = (us, f)
    study["s"]["s"]["lib"]["save"](
        out / "inputs.json",
        dict(
            schemaVersion=1,
            source=data["sources"][0]["sha"],
            frames=frames,
            ocr=lib["digest"](source / "ocr.json"),
            parent=lib["digest"](source / "index.json"),
        ),
    )
    return frames


def stable_groups(rows):
    groups = []
    for row in sorted(rows, key=lambda r: r["us"]):
        pair = row["crop"]
        if not pair or pair != row["large"]:
            continue
        if (
            not groups
            or groups[-1][-1]["crop"] != pair
            or row["us"] - groups[-1][-1]["us"] > 300000
            or any(abs(a - b) > 40 for a, b in zip(row["box"], groups[-1][-1]["box"], strict=True))
        ):
            groups.append([])
        groups[-1].append(row)
    return [g for g in groups if len(g) >= 2]


def merge(out, source=None):
    s = study["s"]
    inputs = out / "inputs.json"
    meta = s["read"](inputs)
    ocr = lib["read_verified"]((source or out) / "ocr.json")
    if (
        meta["ocr"] != lib["digest"]((source or out) / "ocr.json")
        or ocr["source"] != meta["source"]
    ):
        raise ValueError("Source changed")
    frames = meta["frames"]
    rows = {int(k): dict(us=int(k), box=f["box"]) for k, f in frames.items()}
    receipts = {}
    model = None
    for start, ids in study["batches"](frames, 6):
        for mode in ("crop", "large"):
            file = out / f"4b-{mode}-6-{start}.json"
            record = s["read"](file)
            params = record["settings"]
            identity = [params[k] for k in ("exe", "model", "mmproj", "args")]
            if model is None:
                model = identity
            if (
                model != identity
                or ids != params["ids"]
                or params["inputs"] != s["sha"](inputs)
                or mode != params["form"]
                or not params["prompt"].startswith(study["PROMPT"])
            ):
                raise ValueError("Unmatched input")
            receipts[file.name] = s["sha"](file)
            parsed = study["parse"](record["raw"], ids, allow_digits=True)
            for j, us in enumerate(ids):
                if lib["digest"](out / f"{mode}-{us}.png") != frames[str(us)]["images"][mode]:
                    raise ValueError("Field image changed")
                values = [parsed[j][k] for k in ("combo", "damage")] if parsed else None
                rows[us][mode] = values if values and all(v and v > 0 for v in values) else None
    if source:
        parent = lib["read_verified"](source / "index.json")
        if (
            meta["parent"] != lib["digest"](source / "index.json")
            or parent["sources"][0]["sha"] != ocr["source"]
        ):
            raise ValueError("Different coarse observations")
        original = s["read"](source / "inputs.json")
        if parent["inputs"] != s["sha"](source / "inputs.json"):
            raise ValueError("Changed inputs")
        for row in parent["rows"]:
            rows[row["us"]] = row
    candidates = {}
    for g in stable_groups(rows.values()):
        combo, damage = g[0]["crop"]
        label = f"连击{combo}，累计伤害{damage}"
        if label in candidates:
            candidates[label] = None
            continue
        t = g[0]["us"]
        folder = out if str(t) in frames else source
        images = frames if folder == out else original["frames"]
        file = folder / f"crop-{t}.png"
        sha = images[str(t)]["images"]["crop"]
        if lib["digest"](file) != sha:
            raise ValueError("Crop changed")
        candidates[label] = dict(
            us=t,
            previousUs=max(0, t - 133333),
            followingUs=g[1]["us"],
            support=[r["us"] for r in g],
            file=str(file),
            sha256=sha,
            tags=[label],
        )
    confirmed = {k: v for k, v in candidates.items() if v}
    lib["save"](
        out / "index.json",
        dict(
            schemaVersion=1,
            kind="combo",
            focus="*",
            labels=list(confirmed),
            inputs=s["sha"](inputs),
            receipts=receipts,
            rows=list(rows.values()),
            sources=[dict(sha=meta["source"], confirmed=confirmed)],
        ),
    )
    print(list(confirmed))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("path", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    asyncio.run(scan(args.path, args.out))
    frames = prepare(args.path, args.out)
    if frames:
        study["run"](args.out, "4b", "crop,large", 6, len(frames))
    merge(args.out)
    if frames:
        dense = args.out / "dense"
        extra = refine(args.path, args.out, dense)
        if extra:
            study["run"](dense, "4b", "crop,large", 6, len(extra))
        merge(dense, args.out)
