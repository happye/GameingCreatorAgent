"""T03 local calibration: actual beat proposal vs locked voice cut, two music beds."""

import asyncio
import json
import math
import runpy
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

from gamingcreator.application.beat_snap import snap_to_beats
from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.creation_narration import NarrationSelection
from gamingcreator.infrastructure.media_process import MediaOutputLimit, run_media_process
from gamingcreator.infrastructure.music_beats import analyze_track
from gamingcreator.infrastructure.music_library import MusicLibrary
from gamingcreator.infrastructure.narration_mix import narration_filter

s = runpy.run_path(str(Path(__file__).with_name("align-shot-words.py")))
read = s["read"]
digest = s["digest"]
W = s["W"].parent
MUSIC = ("5965fe35bbd54282a632d81c5b27df3b", "2cf50c635175410ea92eddbd828c1cab")
# Source starts fixed before beat fitting. Last two rows use the second recording.
STARTS = (10.4, 24.65, 41.35, 49.046444, 54.9, 61.0, 73.15, 20.15, 24.9)


def timeline(spans, starts=STARTS):
    rows = []
    offset = 0
    for i, (span, start) in enumerate(zip(spans, starts, strict=True)):
        end = math.ceil(span["endSample"] / 735)
        rows.append(
            dict(run="60c" if i < 7 else "36f", start=start, count=end - offset, offset=offset)
        )
        offset = end
    return rows


def proposal(rows, grid, limit):
    clips = [
        dict(
            clipId=str(i),
            startUs=round(r["start"] * 1e6),
            endUs=round(r["start"] * 1e6) + math.ceil(r["count"] * 1e6 / 30),
            speed=dict(numerator=1, denominator=1),
            transitionIn=dict(type="cut", frames=0),
        )
        for i, r in enumerate(rows)
    ]
    return snap_to_beats(
        clips, 30, grid["beatsUs"], grid["durationUs"], limit, [r["run"] for r in rows]
    )


def constrained(rows, beats):
    # Move only the shared boundary. Keep the original source-to-output map.
    edits = [dict(r) for r in rows]
    for i in range(1, len(rows)):
        cut = rows[i]["offset"]
        delta = min(beats, key=lambda b: abs(b - cut)) - cut
        if abs(delta) > 4 or not delta:
            continue
        edits[i - 1]["count"] += delta
        edits[i]["offset"] += delta
        edits[i]["count"] -= delta
        edits[i]["start"] += delta / 30
    return edits


def audio(path):
    with av.open(str(path)) as con:
        frames = [f.to_ndarray() for f in con.decode(audio=0)]
    return np.concatenate(frames, axis=1).mean(axis=0).astype(float)


async def mix(folder, video, voice, tracks, mode, duck, punch, frames, gains=None):
    out = folder / (mode + ".mp4")
    total = frames * 1600
    d = frames / 30
    wav = s["JOBS"] / voice["job"] / "result/narration.wav"
    sel = NarrationSelection(
        voice["job"], digest(wav.parent / "receipt.json"), 0, 0.0, "narration-v1" if duck else "off"
    )
    args = [
        ".tools/ffmpeg/bin/ffmpeg.exe",
        "-nostdin",
        "-loglevel",
        "error",
        "-n",
        "-i",
        str(video),
        "-i",
        str(wav),
    ]
    filters = []
    for ix, t in enumerate(tracks):
        args += ["-i", str(t.path)]
        level = f",volume={gains[ix]}dB" if gains is not None else ""
        filters.append(
            f"[{ix + 2}:a]aresample=48000,aformat=channel_layouts=stereo,asetpts=N/SR/TB{level}[bg{ix}]"
        )
    if len(tracks) == 2:
        filters += [
            "[bg0]atrim=end_sample=975360[head]",
            "[head][bg1]acrossfade=d=0.8:c1=tri:c2=tri[bedraw]",
        ]
        bed = "bedraw"
    else:
        bed = "bg0"
    filters.append(
        f"[{bed}]atrim=end_sample={total},volume=-17dB,afade=t=in:d=0.3,afade=t=out:st={d - 1}:d=1[bed]"
    )
    filters.append(narration_filter(sel, frames, 30, 1))
    if punch:
        # Three short emphasis crops. Keep the reward region and duck card untouched.
        filters.append(
            "[0:v]split=2[plain][fx];[fx]crop=1216:684,scale=1280:720[zoom];[plain][zoom]overlay=enable='between(t,5.5,6.0)+between(t,11.7,12.2)+between(t,30.6,31.1)'[shown]"
        )
    limit = MediaOutputLimit(out.resolve(), 100 * 1024**2)
    args += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[shown]" if punch else "0:v",
        "-map",
        "[mixed]",
    ]
    args += (
        ["-c:v", "libx264", "-crf", "18", "-preset", "veryfast", "-pix_fmt", "yuv420p"]
        if punch
        else ["-c:v", "copy"]
    )
    args += [
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-movflags",
        "+faststart",
        "-fs",
        str(limit.max_bytes),
        str(out),
    ]
    await run_media_process(args, CancellationContext("t03-mix", 200), output_limit=limit)
    assert out.stat().st_size < limit.max_bytes
    with av.open(str(out)) as con:
        stamps = [float(f.pts * f.time_base) for f in con.decode(video=0)]
    assert len(stamps) == frames and all(abs(i / 30 - t) < 0.001 for i, t in enumerate(stamps))
    signal = audio(out)
    assert total <= len(signal) < total + 1024
    return dict(
        file=out.name,
        sha=digest(out),
        bytes=out.stat().st_size,
        peak=round(float(np.abs(signal).max()), 5),
        rms=round(float(np.mean(signal**2) ** 0.5), 5),
        duck=duck,
        punch=punch,
        music=[t.sha256 for t in tracks],
    )


async def main():
    folder = Path(mkdtemp(prefix="t03-", dir=W))
    print(folder, flush=True)
    job = s["probe"]["VOICES"]["fish"]
    root = s["JOBS"] / job / "result"
    voice = read(root / "receipt.json")
    assert (
        voice["wavSha256"] == digest(root / "narration.wav")
        and voice["audio"]["sampleRate"] == 22050
    )
    v = dict(job=job, start=0, end=voice["audio"]["sampleCount"])
    media = {}
    for prefix in ("36f", "60c"):
        mf = next(
            Path("artifacts/心动小镇-下班以后-1217").glob(
                "runs/" + prefix + "*/media/media-manifest.json"
            )
        )
        m = read(mf)["media"]
        assert digest(Path(m["sourcePath"])) == m["sha256"]
        media[prefix] = m
    lib = MusicLibrary(Path.cwd())
    tracks = [
        lib.resolve(t, digest(Path(".cache/workspace/music") / t / "receipt.json")) for t in MUSIC
    ]
    grids = [await analyze_track(Path.cwd(), t, CancellationContext("t03", 120)) for t in tracks]
    rows = timeline(voice["captionSpans"])
    frames = sum(x["count"] for x in rows)
    beats = [round(t * 30 / 1e6) for t in grids[0]["beatsUs"]]
    snapped = constrained(rows, beats)
    proposed = proposal(rows, grids[0], 700)
    assert proposed["beforeSeconds"] == frames / 30
    for plan in (rows, snapped):
        for i, r in enumerate(plan):
            assert all(
                a["start"] + a["count"] / 30 <= r["start"] + 1e-6
                for a in plan[:i]
                if a["run"] == r["run"]
            )
    print("default", proposed["beforeSeconds"], proposed["afterSeconds"], flush=True)
    study = dict(
        version=1,
        voice=voice,
        tracks=[t.public() for t in tracks],
        grids=grids,
        proposal=proposed,
        variants={},
        exports=[],
    )
    for key, plan in [("straight", rows), ("locked", snapped)]:
        errors = [
            abs(min(beats, key=lambda b: abs(b - r["offset"])) - r["offset"]) for r in plan[1:]
        ]
        print(key, errors, flush=True)
        video = await s["render_layout"](folder, media, v, key, plan)
        study["variants"][key] = dict(video=video, errorFrames=errors)
        (folder / "timing.json").write_text(json.dumps(study, ensure_ascii=False), encoding="utf8")
    for mode, source, music, duck, punch in [
        ("direct", "straight", tracks[:1], False, False),
        ("snap", "locked", tracks[:1], False, False),
        ("dip", "locked", tracks[:1], True, False),
        ("accent", "locked", tracks[:1], True, True),
        ("sections", "locked", tracks[::-1], True, False),
    ]:
        result = await mix(folder, folder / (source + ".mp4"), v, music, mode, duck, punch, frames)
        print(mode, result["peak"], result["rms"], flush=True)
        study["exports"].append(result)
        out = folder / "rhythm.json"
        out.write_text(json.dumps(study, ensure_ascii=False), encoding="utf8")
        out.with_suffix(".json.sha256").write_text(digest(out), encoding="ascii")


if __name__ == "__main__":
    asyncio.run(main())
