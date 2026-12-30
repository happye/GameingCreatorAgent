"""L01. Read real source clocks and historical window boundaries without provider access."""

import argparse
import hashlib
import json
import sys
import time
from collections import Counter, defaultdict
from fractions import Fraction
from pathlib import Path
from tempfile import mkdtemp

import av

ROOT = Path(".cache/scratch/shot95")
VERSION = f"probe-2-av{av.__version__}"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def save(path, data):
    raw = json.dumps(data, ensure_ascii=False, sort_keys=True).encode()
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(raw)
    tmp.replace(path)
    path.with_suffix(".sha256").write_text(hashlib.sha256(raw).hexdigest(), encoding="ascii")


def restore(path, key):
    if not path.exists() or not path.with_suffix(".sha256").exists():
        return None
    if sha(path) != path.with_suffix(".sha256").read_text("ascii"):
        raise ValueError("checkpoint digest")
    obj = json.loads(path.read_bytes())
    if obj["key"] != key:
        raise ValueError("wrong source or probe")
    return obj


def historical():
    refs = defaultdict(set)
    windows = defaultdict(list)
    for p in sorted(Path("artifacts").glob("*/runs/*/media/media-manifest.json")):
        manifest = json.loads(p.read_bytes())
        if manifest.get("status") != "completed":
            continue
        h = manifest["media"]["sha256"]
        refs[h].add(p.parts[1])
        cov = p.parents[1] / "analysis_coverage.json"
        if cov.exists():
            d = json.loads(cov.read_bytes())
            if d["sourceSha256"] != h or d["runId"] != cov.parent.name:
                raise ValueError(cov)
            d["originSeconds"] = manifest["media"]["originSeconds"]
            windows[h].append(d)
    return refs, windows


def marks(duration, windows, video_start=0):
    targets = {"start": 0, "middle": duration // 2, "tail": max(0, duration - 500000)}
    if windows:
        coverage = max(windows, key=lambda d: len(d["windows"]))
        rows = coverage["windows"]
        shift = round((Fraction(**coverage["originSeconds"]) - video_start) * 1000000)
        if len(rows) > 1:
            border = rows[len(rows) // 2]["startUs"] + shift
            if 100000 < border < duration - 100000:
                targets.update(before=border - 100000, after=border + 100000)
    return targets


def probe(path, key, windows):
    with av.open(str(path)) as src:
        v = src.streams.video[0]
        origin = v.start_time or 0
        unit = v.time_base * 1000000
        duration = round(v.duration * unit)
        frames = {}
        for name, target in marks(duration, windows, origin * v.time_base).items():
            src.seek(origin + int(target / unit), stream=v)
            for f in src.decode(v):
                t = round((f.pts - origin) * unit)
                if t >= target:
                    pixels = f.to_ndarray(format="rgb24")
                    frames[name] = dict(
                        targetUs=target,
                        pts=f.pts,
                        relativeUs=t,
                        errorUs=t - target,
                        sha256=hashlib.sha256(pixels).hexdigest(),
                    )
                    break
            else:
                raise ValueError((path, target))
        return dict(
            schemaVersion=1,
            key=key,
            durationUs=duration,
            originPts=origin,
            timeBase=str(v.time_base),
            frames=frames,
        )


def peak():
    if sys.platform != "win32":
        return None
    import ctypes as c

    class Memory(c.Structure):
        _fields_ = [
            ("size", c.c_uint32),
            ("faults", c.c_uint32),
            ("peak", c.c_size_t),
            ("rest", c.c_size_t * 7),
        ]

    m = Memory()
    m.size = c.sizeof(m)
    if c.windll.psapi.GetProcessMemoryInfo(c.c_void_p(-1), c.byref(m), m.size):
        return m.peak
    return None


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--resume", type=Path)
    parser.add_argument("--stop-after", type=int)
    args = parser.parse_args()
    folder = args.resume or Path(mkdtemp(dir=ROOT, prefix="l01-"))
    if folder.resolve().parent != ROOT.resolve() or not folder.name.startswith("l01-"):
        raise ValueError(folder)
    print(folder, flush=True)
    start = time.perf_counter()
    refs, windows = historical()
    paths = [
        p
        for p in sorted(Path("GameVideos").rglob("*.mp4"))
        if p.parent.name not in ("cut", "录音") and p.stem != "心动小镇｜我的第二人生"
    ]
    rows = []
    for path in paths:
        t = time.perf_counter()
        h = sha(path)
        elapsed = time.perf_counter() - t
        covers = windows[h]
        key = [VERSION, h, hashlib.sha256(json.dumps(covers, sort_keys=True).encode()).hexdigest()]
        checkpoint = folder / (h + ".json")
        result = restore(checkpoint, key)
        hit = result is not None
        if not hit:
            result = probe(path, key, covers)
            save(checkpoint, result)
        rows.append(
            dict(
                path=str(path),
                source=h,
                reused=hit,
                projects=sorted(refs[h]),
                coverage=[
                    dict(run=c["runId"], status=Counter(w["status"] for w in c["windows"]))
                    for c in covers
                ],
                seconds=time.perf_counter() - t,
                hashSeconds=elapsed,
                checkpoint=sha(checkpoint),
            )
        )
        if args.stop_after == len(rows):
            break
    report = dict(
        schemaVersion=1,
        elapsed=time.perf_counter() - start,
        peakBytes=peak(),
        assets=rows,
        total=len(paths),
        finished=len(rows) == len(paths),
    )
    out = folder / f"pass-{time.time_ns()}.json"
    save(out, report)
    print(out, len(rows), sum(r["reused"] for r in rows), report["elapsed"], report["peakBytes"])


if __name__ == "__main__":
    main()
