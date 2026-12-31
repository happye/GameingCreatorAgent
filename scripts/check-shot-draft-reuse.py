"""Check decoded output pixels over every full second of source reuse, including distant repeats."""

import runpy
import sys
from itertools import combinations
from pathlib import Path
from tempfile import mkdtemp

import numpy as np

px = runpy.run_path(str(Path(__file__).with_name("check-shot-retimed-pixels.py")))
read, sha = px["read"], px["sha"]


def folder(root, arm, game, retimed):
    if arm == "original":
        return root.parents[3]
    return root.parent if game != "nikki" else retimed


def all_pairs(lines, hints):
    clips = [
        (i, r["offset"], r["B"]["pick"]["clip"]) for i, r in enumerate(lines, 1) if r["B"]["pick"]
    ]
    for (i, p, a), (j, q, b) in combinations(clips, 2):
        if a["sourceSha256"] != b["sourceSha256"]:
            continue
        lo = max(a["startUs"], b["startUs"])
        hi = min(a["endUs"], b["endUs"])
        if hi - lo < 1000000:
            continue
        first = p * 1000000 + (lo - a["startUs"]) * 30
        second = q * 1000000 + (lo - b["startUs"]) * 30
        yield dict(
            source=a["sourceSha256"],
            prev=i,
            now=j,
            start=lo,
            end=hi,
            first=first,
            second=second,
            lag=second - first,
            hint=[i, j] in hints,
        )


def inspect_pairs(plan, frames, pairs):
    events = []
    for e in pairs:
        if e["end"] - e["start"] < 1000000:
            continue
        a, b = [round(e[key] / 1e6) for key in ("first", "second")]
        n = (e["end"] - e["start"]) * 30 // 1000000
        # Source times landing between output frames can shift correspondence by one frame.
        first = frames[a + 1 : a + n - 1].astype(np.int16)
        options = []
        for d in (-1, 0, 1):
            second = frames[b + 1 + d : b + n - 1 + d]
            assert len(second) == len(first) == n - 2
            diff = np.abs(first - second).mean(axis=(1, 2))
            options.append((float(np.median(diff)), float(np.percentile(diff, 95)), d))
        median, p95, shift = min(options)
        events.append(
            dict(
                **e,
                median=median,
                p95=p95,
                shift=shift,
                text=[plan[i - 1]["text"] for i in (e["prev"], e["now"])],
            )
        )
    return events


def verify(path, retimed):
    x = read(path)
    arm, game = path.stem.split("-")
    root = folder(path.parent, arm, game, retimed)
    movie = root / f"{game}.mp4"
    assert sha(movie) == x["video"] and sha(root / "drafts.json") == x["input"]
    plan = read(root / "drafts.json")["games"][game]["lines"]
    frames = px["frames"](movie)
    assert len(frames) == plan[-1]["offset"] + plan[-1]["frames"]
    events = inspect_pairs(plan, frames, x["pairs"])
    direct = inspect_pairs(plan, frames, all_pairs(plan, x["hints"]))
    print(
        path.stem,
        len(direct),
        len(events),
        sum(e["hint"] for e in events),
        sum(e["p95"] < 6 for e in events),
        round(max(e["p95"] for e in events), 2),
        flush=True,
    )
    return dict(input=sha(path), video=x["video"], totals=x["totals"], events=events, direct=direct)


def main(root, retimed):
    out = root if root.name.startswith("decoded-") else Path(mkdtemp(dir=root, prefix="decoded-"))
    print(out, flush=True)
    for path in sorted(out.parent.glob("*-*.json")):
        if (out / path.name).exists():
            record = read(out / path.name)
            assert record["input"] == sha(path) and "direct" in record
            continue
        px["s"]["lib"]["save"](out / path.name, dict(schemaVersion=1, **verify(path, retimed)))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
