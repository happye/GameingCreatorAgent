"""T01. Compare centered, onset and visibly slowed readings on one local voice track."""

import asyncio
import math
import runpy
import sys
import wave
from pathlib import Path
from tempfile import mkdtemp

from gamingcreator.infrastructure.media_process import MediaOutputLimit, run_media_process

e = runpy.run_path(str(Path(__file__).with_name("export-shot-damage.py")))
s = e["s"]


def clusters(readings, value):
    groups = []
    last = None
    for i in sorted(readings):
        v = readings[i]
        if v is None:
            continue
        if v == value:
            if last is None or i - last > 4:
                groups.append([])
            groups[-1].append(i)
            last = i
        else:
            last = None
    return groups


def schedule(row, readings, mode):
    n = math.ceil(row["samples"] / 735)
    start = math.floor(row["onset"] * 30)
    stop = math.ceil(row["end"] * 30)
    hits = max(clusters(readings, row["value"]), key=len)
    first, last = hits[0], hits[-1]
    if mode == "slow":
        frames = (
            list(range(first - start, first))
            + [first + j * (last - first + 1) // (stop - start) for j in range(stop - start)]
            + list(range(last + 1, last + 1 + n - stop))
        )
    else:
        pos = n // 2 if mode == "center" else start
        frames = list(range(first - pos, first - pos + n))
    assert len(frames) == n and all(
        y - x in (0, 1) for x, y in zip(frames, frames[1:], strict=False)
    )
    return dict(frames=frames, start=start, stop=stop, hits=hits, value=row["value"])


def audio(folder, out, voices):
    with wave.open(str(out / "voice.wav"), "wb") as w:
        w.setparams((1, 2, 22050, 0, "NONE", ""))
        for row in voices:
            p = folder / f"{row['value']}-22050.wav"
            assert s["sha"](p) == row["sha"]
            with wave.open(str(p)) as f:
                n = f.getnframes()
                assert n == row["samples"]
                w.writeframes(f.readframes(n) + bytes(2 * ((-n) % 735)))


def graph(plans):
    blocks = []
    for plan in plans:
        ids = plan["frames"]
        a = 0
        while a < len(ids):
            step = int(a + 1 < len(ids) and ids[a + 1] != ids[a])
            j = a + 1
            while j < len(ids) and ids[j] == ids[a] + step * (j - a):
                j += 1
            blocks.append((ids[a], j - a, step))
            a = j
    parts = [f"[0:v]split={len(blocks)}" + "".join(f"[i{i}]" for i in range(len(blocks)))]
    for i, (first, n, step) in enumerate(blocks):
        loop = f",loop=loop={n - 1}:size=1:start=0" if not step and n > 1 else ""
        parts.append(
            f"[i{i}]trim=start_frame={first}:end_frame={first + (n if step else 1)}{loop},setpts=N/(30*TB)[o{i}]"
        )
    parts.append(
        "".join(f"[o{i}]" for i in range(len(blocks)))
        + f"concat=n={len(blocks)}:v=1:a=0,setpts=N/(30*TB),scale=1280:720[out]"
    )
    return ";".join(parts)


async def run(folder, root):
    out = Path(mkdtemp(dir=folder, prefix="align-"))
    print(out, flush=True)
    voices = s["read"](folder / "voice.json")["rows"]
    readings = s["read"](root / "numbers.json")
    assert readings["parent"] == s["sha"](root.parent / "search.json")
    source = s["read"](root.parent / "search.json")["source"]
    src = s["read"](root.parent.parents[3] / (source + ".json"))
    assert s["sha"](Path(src["path"])) == source
    values = {int(i): x["value"] for i, x in readings["records"].items()}
    audio(folder, out, voices)
    for mode in ("center", "onset", "slow"):
        plans = [schedule(r, values, mode) for r in voices]
        ids = [i for p in plans for i in p["frames"]]
        assert all(abs(src["times"][i] - src["times"][0] - i * 1e6 / 30) < 1 for i in ids)
        path = out / f"{mode}.mp4"
        limit = MediaOutputLimit(path.resolve(), 24 * 1024**2)
        args = [
            ".tools/ffmpeg/bin/ffmpeg.exe",
            "-nostdin",
            "-loglevel",
            "error",
            "-n",
            "-i",
            src["path"],
            "-i",
            str(out / "voice.wav"),
            "-filter_complex",
            graph(plans),
            "-map",
            "[out]",
            "-map",
            "1:a:0",
            "-r",
            "30",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "18",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            "-fs",
            str(limit.max_bytes),
            str(path),
        ]
        await run_media_process(
            args, e["d"]["CancellationContext"]("spoken", 150), output_limit=limit
        )
        assert path.stat().st_size < limit.max_bytes
        s["s"]["lib"]["save"](
            out / f"{mode}.json",
            dict(
                schemaVersion=1,
                source=source,
                numbers=s["sha"](root / "numbers.json"),
                voice=s["sha"](folder / "voice.json"),
                audio=s["sha"](out / "voice.wav"),
                sha=s["sha"](path),
                plans=plans,
            ),
        )
        print(mode, len(ids), len(ids) - len(set(ids)), path.stat().st_size, flush=True)


if __name__ == "__main__":
    asyncio.run(run(*map(Path, sys.argv[1:])))
