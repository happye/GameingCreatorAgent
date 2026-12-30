"""T03: match decoded background residual loudness between sections, without touching originals."""

import asyncio
import hashlib
import json
import re
import runpy
import subprocess
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("compare-shot-rhythm.py")))
digest = s["digest"]
ff = ".tools/ffmpeg/bin/ffmpeg.exe"


def decode(path):
    data = subprocess.run(
        [
            ff,
            "-nostdin",
            "-loglevel",
            "error",
            "-i",
            str(path),
            "-vn",
            "-af",
            "aresample=48000,aformat=channel_layouts=stereo",
            "-f",
            "f32le",
            "-",
        ],
        check=True,
        capture_output=True,
    ).stdout
    return np.frombuffer(data, "<f4").reshape(-1, 2)


def meter(signal):
    args = [
        ff,
        "-nostdin",
        "-hide_banner",
        "-f",
        "f32le",
        "-ar",
        "48000",
        "-ac",
        "2",
        "-i",
        "-",
        "-af",
        "ebur128=framelog=verbose",
        "-f",
        "null",
        "-",
    ]
    log = subprocess.run(
        args, input=signal.astype("<f4").tobytes(), check=True, capture_output=True
    ).stderr.decode(errors="replace")
    return float(re.findall(r"I:\s+([-0-9.]+) LUFS", log)[-1])


def measure(path, ref):
    mix = decode(path)
    bed = mix[: len(ref)] - ref
    video = hashlib.sha256()
    with av.open(str(path)) as f:
        for pkt in f.demux(video=0):
            video.update(bytes(pkt))
    return dict(
        video=video.hexdigest(),
        residual=[meter(bed[: 19 * 48000]), meter(bed[21 * 48000 :])],
        mix=meter(mix),
        peak=float(np.abs(mix).max()),
    )


async def main(root):
    path = root / "rhythm.json"
    assert digest(path) == path.with_suffix(".json.sha256").read_text()
    r = json.loads(path.read_bytes())
    folder = Path(mkdtemp(dir=root, prefix="matched-"))
    print(folder, flush=True)
    v = r["voice"]
    wav = s["s"]["JOBS"] / v["jobId"] / "result/narration.wav"
    assert digest(wav) == v["wavSha256"]
    ref = decode(wav)
    lib = s["MusicLibrary"](Path.cwd())
    tracks = [lib.resolve(t["trackId"], t["trackReceiptSha256"]) for t in reversed(r["tracks"])]
    for t, k in zip(tracks, reversed(r["tracks"]), strict=True):
        assert t.sha256 == k["mediaSha256"]
    values = {}
    for exp in r["exports"]:
        if exp["file"] in ("dip.mp4", "sections.mp4"):
            p = root / exp["file"]
            assert digest(p) == exp["sha"]
            values[p.stem] = measure(p, ref)
    gains = [
        round(x - y, 2)
        for x, y in zip(values["dip"]["residual"], values["sections"]["residual"], strict=True)
    ]
    print(values, gains, flush=True)
    assert all(g <= 17 and np.isfinite(g) for g in gains)
    locked = root / "locked.mp4"
    assert digest(locked) == r["variants"]["locked"]["video"]["sha"]
    result = await s["mix"](
        folder, locked, dict(job=v["jobId"]), tracks, "matched", True, False, 1332, gains
    )
    values["matched"] = measure(folder / "matched.mp4", ref)
    print(values["matched"])
    assert len({x["video"] for x in values.values()}) == 1
    assert values["matched"]["peak"] < 1
    out = folder / "audit.json"
    out.write_text(
        json.dumps(
            dict(schemaVersion=1, source=digest(path), gains=gains, values=values, export=result)
        ),
        encoding="utf8",
    )
    out.with_suffix(".sha256").write_text(digest(out))
    (folder / "index.html").write_text(
        """<!doctype html><meta charset=utf-8><title>两段配乐核对</title><style>body{max-width:960px;margin:2em auto;background:#14253a;color:#eee;font:18px system-ui}video{width:100%}button{padding:10px;margin:8px}</style><h1>两段配乐核对</h1><video id="v" src="../dip.mp4" controls></video>
 <button onclick="change('../dip.mp4')">同一首</button><button onclick="change('../sections.mp4')">换曲原版</button><button onclick="change('matched.mp4')">换曲校准版</button><button onclick="v.currentTime=17">听衔接</button>
 <p>画面和旁白固定。对比配乐时，先听第一版和第三版。第二版用于核对原始音量差。</p>
 <script>const v=document.getElementById('v');function change(url){let t=v.currentTime,play=!v.paused;v.onloadedmetadata=()=>{v.currentTime=t;if(play)v.play()};v.src=url}</script>""",
        encoding="utf8",
    )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
