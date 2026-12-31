"""T01: measure local word onsets, render controlled variants using the original WAV."""

import asyncio
import hashlib
import json
import math
import runpy
import subprocess
import wave
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.media_process import MediaOutputLimit, run_media_process

probe = runpy.run_path(str(Path(__file__).with_name("probe-shot-words.py")))
W = probe["W"]
JOBS = probe["JOBS"]
# Fixed candidate ranges and proposed evidence anchors. Calibration only.
SCENES = {
    "duck": (1, 0, [("鸭子", "60c", 55.046444, 56.046445, 56.046444)]),
    "fish": (3, 0, [("鲈鱼", "60c", 49.046444, 52.046445, 51.046444)]),
    "garden": (
        8,
        3,
        [("园艺", "60c", 63.046444, 65.046445, 64.046444), ("烹饪", "36f", 4.0, 6.000001, 5.0)],
    ),
}


def read(p):
    return json.loads(p.read_bytes())


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def pcm(path):
    with wave.open(str(path)) as f:
        assert f.getnchannels() == 1 and f.getsampwidth() == 2 and f.getframerate() == 22050
        return np.frombuffer(f.readframes(f.getnframes()), "<i2").astype(float)


def correlate(src, ref):
    n = 1 << (len(src) + len(ref) - 2).bit_length()
    curve = np.fft.irfft(np.fft.rfft(src, n) * np.fft.rfft(ref[::-1], n))
    return int(np.argmax(curve)) - len(ref) + 1, float(
        curve.max() / np.linalg.norm(src) / np.linalg.norm(ref)
    )


def measure(folder):
    requests = []
    voices = {}
    for key, (index, rate, _scenes) in SCENES.items():
        job = probe["VOICES"][key]
        root = JOBS / job / "result"
        r = read(root / "receipt.json")
        wav = root / "narration.wav"
        assert r["wavSha256"] == digest(wav) and r["jobId"] == job
        spans = r["captionSpans"]
        s, e = spans[index - 1]["endSample"], spans[index]["endSample"]
        text = spans[index]["text"]
        for hz in (16000, 22050):
            requests.append(
                dict(
                    text=text,
                    voice=r["voice"]["description"],
                    sampleRate=hz,
                    rate=rate,
                    path=str((folder / f"{key}-{hz}.wav").resolve()),
                )
            )
        voices[key] = dict(job=job, sha=r["wavSha256"], start=s, end=e, text=text, rate=rate)
    req = folder / "voice-input.json"
    req.write_text(json.dumps(requests), encoding="ascii")
    subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            "scripts/measure-shot-words.ps1",
            "-File",
            str(req),
        ],
        check=True,
        timeout=90,
    )
    for key, v in voices.items():
        orig = pcm(JOBS / v["job"] / "result/narration.wav")[v["start"] : v["end"]]
        lag, similarity = correlate(orig, pcm(folder / f"{key}-22050.wav"))
        assert abs(lag) < 220 and similarity > 0.995

        def clocks(k, hz):
            return [
                tuple(map(int, line.split()))
                for line in (folder / f"{k}-{hz}.wav.txt").read_text().splitlines()
            ]

        words = {}
        for (pos, count, t), (j, leng, u) in zip(
            clocks(key, 16000), clocks(key, 22050), strict=True
        ):
            assert (pos, count) == (j, leng) and abs(t - u * 16000 / 22050) < 100000
            words[v["text"][pos : pos + count]] = t / 1e7
        v.update(words=words, lag=lag, correlation=similarity)
        print(
            key,
            round(similarity, 5),
            [(term, words[term]) for term, *_ in SCENES[key][2]],
            flush=True,
        )
    return voices


def layout(key, voice, arm):
    frames = math.ceil((voice["end"] - voice["start"]) * 30 / 22050)
    scenes = SCENES[key][2]
    cuts = [0, frames]
    if len(scenes) == 2:
        cuts.insert(1, frames // 2 if arm == "middle" else round(30 * voice["words"][scenes[1][0]]))
    if arm == "reverse":
        scenes = scenes[::-1]
    placements = []
    for (term, run, a, b, anchor), left, right in zip(scenes, cuts[:-1], cuts[1:], strict=True):
        word = voice["words"][term]
        length = (right - left) / 30
        start = (
            (a + b - length) / 2 if arm in ("middle", "reverse") else anchor - (word - left / 30)
        )
        if arm == "protect":
            # Leave context either side of an action; keep the whole nominated span if it fits.
            start = min(max(start, b - length), a) if length >= b - a else anchor - length / 2
        placements.append(
            dict(
                term=term,
                run=run,
                start=start,
                count=right - left,
                offset=left,
                anchor=anchor,
                word=word,
                sourceEvent=[a, b],
            )
        )
    return placements


async def render(folder, media, v, key, arm):
    layout_rows = layout(key, v, arm)
    return await render_layout(folder, media, v, f"{key}-{arm}", layout_rows)


async def render_layout(folder, media, v, stem, layout_rows, *, crf=18):
    out = folder / f"{stem}.mp4"
    args = [".tools/ffmpeg/bin/ffmpeg.exe", "-nostdin", "-loglevel", "error", "-n"]
    filters = []
    for i, p in enumerate(layout_rows):
        m = media[p["run"]]
        assert 0 <= p["start"] and p["start"] + p["count"] / 30 < m["durationUs"] / 1e6
        span = max(p["count"] / 30, p.get("inputSpan", 0))
        args += ["-ss", str(p["start"]), "-t", str(span + 0.2), "-i", m["sourcePath"]]
        timing = ""
        if "sourceSteps" in p:
            steps = p["sourceSteps"]
            assert len(steps) == p["count"] and steps[0] == 0 and steps == sorted(set(steps))
            assert not {"wordWarp", "stretch"}.intersection(p)
            # FFmpeg rejects one long left-nested sum for the 158-frame fixture.
            chunks = [
                "+".join(f"eq(n,{x})" for x in steps[j : j + 16]) for j in range(0, len(steps), 16)
            ]
            select = "+".join(f"({part})" for part in chunks)
            timing = f"select='{select}',setpts=N/(30*TB),"
        if "wordWarp" in p:
            pivot, span = p["wordWarp"]
            word = p["word"] - p["offset"] / 30
            assert (
                "stretch" not in p
                and 0 < pivot < span < p["count"] / 30
                and 0 < word < p["count"] / 30
            )
            before = word / pivot
            after = (p["count"] / 30 - word) / (span - pivot)
            timing = (
                f"setpts='if(lt(T-STARTT,{pivot}),(PTS-STARTPTS)*{before},"
                f"({word}+(T-STARTT-{pivot})*{after})/TB)',"
            )
        if "stretch" in p:
            pivot, span = p["stretch"]
            assert 0 < pivot < span < p["count"] / 30
            factor = (p["count"] / 30 - pivot) / (span - pivot)
            timing = f"setpts='if(lt(T-STARTT,{pivot}),PTS-STARTPTS,({pivot}+(T-STARTT-{pivot})*{factor})/TB)',"
        filters.append(
            f"[{i}:v]{timing}fps=30,scale=1280:720,setsar=1,trim=end_frame={p['count']},setpts=PTS-STARTPTS[v{i}]"
        )
    args += ["-i", str(JOBS / v["job"] / "result/narration.wav")]
    n = len(layout_rows)
    filters.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[v]")
    filters.append(
        f"[{n}:a]atrim=start_sample={v['start']}:end_sample={v['end']},asetpts=PTS-STARTPTS[a]"
    )
    limit = MediaOutputLimit(out.resolve(), 32 * 1024**2)
    args += [
        "-filter_complex",
        ";".join(filters),
        "-map",
        "[v]",
        "-map",
        "[a]",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-movflags",
        "+faststart",
        "-fs",
        str(limit.max_bytes),
        str(out),
    ]
    await run_media_process(args, CancellationContext("t01", 120), output_limit=limit)
    assert out.stat().st_size < limit.max_bytes
    with av.open(str(out)) as con:
        pts = [float(f.pts * f.time_base) for f in con.decode(video=0)]
    assert len(pts) == sum(p["count"] for p in layout_rows) and all(
        abs(x - i / 30) < 0.001 for i, x in enumerate(pts)
    )
    with av.open(str(out)) as con:
        duration = sum(f.samples / f.sample_rate for f in con.decode(audio=0))
    assert abs(duration - (v["end"] - v["start"]) / 22050) < 0.06
    return dict(
        name=out.name, sha=digest(out), layout=layout_rows, frames=len(pts), audioDuration=duration
    )


async def main():
    folder = Path(mkdtemp(prefix="sync-", dir=W))
    print(folder, flush=True)
    voices = measure(folder)
    media = {}
    for prefix in ("36f", "60c"):
        mf = next(
            Path("artifacts/心动小镇-下班以后-1217").glob(
                "runs/" + prefix + "*/media/media-manifest.json"
            )
        )
        m = read(mf)["media"]
        assert digest(Path(m["sourcePath"])) == m["sha256"] and not m["originSeconds"]["numerator"]
        media[prefix] = m
    files = []
    for key, v in voices.items():
        for arm in ["middle", "align", "protect"] + (["reverse"] if key == "garden" else []):
            files.append(await render(folder, media, v, key, arm))
            print(files[-1]["name"], files[-1]["frames"], flush=True)
    out = folder / "sync.json"
    out.write_text(
        json.dumps(dict(version=1, voices=voices, media=media, files=files), ensure_ascii=False),
        encoding="utf8",
    )
    out.with_suffix(".json.sha256").write_text(digest(out), encoding="ascii")


if __name__ == "__main__":
    asyncio.run(main())
