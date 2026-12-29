"""T03. Recheck the exported sound and video, with no inferred human preferences."""

import hashlib
import json
import runpy
import subprocess
import sys
from pathlib import Path
from statistics import median

import av
import numpy as np

study = runpy.run_path(str(Path(__file__).with_name("compare-shot-rhythm.py")))
digest = study["digest"]


def rms(x):
    return np.sqrt(np.mean(x**2, axis=1))


def residual(mix, reference):
    # Includes encoder error; a diagnostic, not an isolated instrument stem.
    n = len(reference) // 4800
    x = reference[: n * 4800].reshape(n, -1)
    diff = mix[: n * 4800].reshape(n, -1) - x
    voice = rms(x)
    db = 20 * np.log10(np.maximum(rms(diff), 1e-9))
    return [
        round(float(np.median(db[mask])), 2) if mask.any() else None
        for mask in (voice > 0.03, voice < 0.001)
    ]


def main(folder):
    path = folder / "rhythm.json"
    assert digest(path) == path.with_suffix(".json.sha256").read_text()
    r = json.loads(path.read_bytes())
    voice = study["s"]["JOBS"] / r["voice"]["jobId"] / "result/narration.wav"
    assert digest(voice) == r["voice"]["wavSha256"]
    data = subprocess.run(
        [
            ".tools/ffmpeg/bin/ffmpeg.exe",
            "-loglevel",
            "error",
            "-nostdin",
            "-i",
            str(voice),
            "-af",
            "aresample=48000,aformat=channel_layouts=stereo",
            "-f",
            "f32le",
            "-",
        ],
        capture_output=True,
        check=True,
    ).stdout
    ref = np.frombuffer(data, "<f4").reshape(-1, 2).mean(axis=1).astype(float)
    titles = [
        "直切 · 固定音量",
        "锁定总长吸附节拍",
        "口播时压低配乐",
        "局部强调动效",
        "按段切换配乐",
    ]
    page = [
        """<!doctype html><meta charset=utf-8><title>T03 节奏对照</title>
<style>body{background:#f4f7fa;color:#1a3347;max-width:1024px;margin:2em auto;padding:0 4%;font:16px/1.65 system-ui}
button{cursor:pointer;border:1px solid #a4bfcc;background:white;padding:10px;border-radius:8px;margin:4px}button.active{background:#005b59;color:white}
video{width:100%;display:block;margin:16px auto;border-radius:12px}table{width:100%;background:white;border-collapse:collapse}
td,th{padding:9px;text-align:left;border-bottom:1px solid #dddddd}</style>
<h1>同一段口播，五种剪法</h1>只在本机试听。配乐授权状态未知，请勿发布。切换版本保留播放位置和播放状态。
<video controls preload="metadata" src="direct.mp4"></video>
<script>const v=document.querySelector('video');function change(b){const t=v.currentTime,play=!v.paused;
document.querySelectorAll('[data-src]').forEach(x=>x.classList.toggle('active',x===b));
v.onloadedmetadata=()=>{v.currentTime=t;if(play)v.play()};v.src=b.dataset.src}</script>"""
    ]
    results = {}
    for title, item in zip(titles, r["exports"], strict=True):
        p = folder / item["file"]
        assert digest(p) == item["sha"]
        mix = study["audio"](p)
        bed = residual(mix, ref)
        h = hashlib.sha256()
        with av.open(str(p)) as container:
            for packet in container.demux(video=0):
                h.update(bytes(packet))
        results[p.stem] = dict(
            video=h.hexdigest(), audio=hashlib.sha256(mix.tobytes()).hexdigest(), residual=bed
        )
        print(p.stem, bed, results[p.stem]["video"][:6], results[p.stem]["audio"][:6])
        selected = "active" if p.stem == "direct" else ""
        page.append(
            f'<button class="{selected}" data-src="{p.name}" onclick="change(this)">{title}</button>'
        )
    assert results["direct"]["audio"] == results["snap"]["audio"]
    assert results["snap"]["video"] == results["dip"]["video"] == results["sections"]["video"]
    assert results["dip"]["audio"] == results["accent"]["audio"]
    page.append("<p>依次比较前两版的剪点、第二与第三版的混音。第四、第五版分别与第三版比较。</p>")
    for t, label in [
        (5.2, "换装"),
        (11.4, "自拍"),
        (15.6, "收竿"),
        (19.4, "配乐切换"),
        (21, "绿头鸭"),
        (30.3, "下午茶"),
        (39, "尾句"),
    ]:
        page.append(f'<button onclick="v.currentTime={t}">{label}</button>')
    page.append("<table><tr><th>版本<th>口播较响时的残差 dBFS<th>停顿残差 dBFS")
    for title, val in zip(titles, results.values(), strict=True):
        page.append(f"<tr><td>{title}<td>{val['residual'][0]}<td>{val['residual'][1]}")
    page.append(
        "</table>每 100 毫秒一窗，以混音减原口播，取各类窗口均方根电平中位数。残差包含编码误差。"
    )
    for k, value in r["variants"].items():
        err = value["errorFrames"]
        print(k, median(err), sum(err) / len(err))
    out = folder / "mix-audit.json"
    out.write_text(
        json.dumps(dict(version=1, input=digest(path), results=results)), encoding="utf8"
    )
    out.with_suffix(".json.sha256").write_text(digest(out), encoding="ascii")
    (folder / "index.html").write_text("".join(page), encoding="utf8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
