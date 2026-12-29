"""Inspect exported frames against source clocks, with no assumed action labels."""

import json
import runpy
import sys
from html import escape
from pathlib import Path

import av
import numpy as np

tools = runpy.run_path(str(Path(__file__).with_name("align-shot-words.py")))
digest = tools["digest"]
LABEL = {
    "middle": "按事件中点",
    "align": "按词起点",
    "protect": "优先完整动作",
    "reverse": "倒序对照",
}


def small(frame):
    return frame.reformat(width=160, height=90, format="gray").to_ndarray().astype(np.int16)


def reference(path, t):
    with av.open(path) as src:
        stream = src.streams.video[0]
        src.seek(int(max(0, t - 0.15) / stream.time_base), stream=stream)
        samples = []
        for f in src.decode(video=0):
            actual = float(f.pts * f.time_base)
            if abs(actual - t) < 0.09:
                samples.append((actual, small(f)))
            if actual > t + 0.09:
                break
    assert samples
    return min(samples, key=lambda x: abs(x[0] - t))


def audit(folder):
    p = folder / "sync.json"
    assert digest(p) == p.with_suffix(".json.sha256").read_text()
    d = json.loads(p.read_bytes())
    targets = {}
    for m in d["media"].values():
        assert digest(Path(m["sourcePath"])) == m["sha256"]
    page = [
        """<!doctype html><meta charset=utf-8><title>T01 词音与动作</title>
<style>body{background:#eef3f8;color:#183556;max-width:1100px;margin:2em auto;font:16px/1.65 system-ui;padding:0 3%}section{background:white;border-radius:16px;padding:18px;margin:18px 0}
video{width:100%;display:block;border-radius:8px;margin:10px 0}button{padding:8px;margin:3px;border:0;border-radius:6px;background:#136958;color:white;cursor:pointer}
small{color:#536884}nav{display:flex;gap:20px}</style><h1>词音与动作 · 原配音对照</h1>每组使用同一段原配音。误差是与指定原帧的时间差，正数表示原帧晚于词起点。不能代替人听与动作判断。
<nav><a href="#duck">鸭子</a><a href="#fish">收竿</a><a href="#garden">园艺与烹饪</a></nav>"""
    ]
    records = []
    for key, voice in d["voices"].items():
        source = tools["JOBS"] / voice["job"] / "result/narration.wav"
        assert digest(source) == voice["sha"]
        original = tools["pcm"](source)[voice["start"] : voice["end"]]
        page.append(f'<h2 id="{key}">{escape(voice["text"])}</h2>')
        for file in d["files"]:
            if not file["name"].startswith(key + "-"):
                continue
            path = folder / file["name"]
            assert digest(path) == file["sha"]
            with av.open(str(path)) as video:
                frames = [(float(f.pts * f.time_base), small(f)) for f in video.decode(video=0)]
            with av.open(str(path)) as audio:
                samples = np.concatenate([f.to_ndarray().ravel() for f in audio.decode(audio=0)])
                assert audio.streams.audio[0].rate == 22050
            lag, corr = tools["correlate"](samples, original)
            assert abs(lag) < 220 and corr > 0.92
            page.append(
                f'<section><b>{LABEL[path.stem.split("-")[1]]}</b><video controls preload="metadata" src="{path.name}"></video>'
            )
            for seg in file["layout"]:
                identity = seg["run"], seg["anchor"]
                if identity not in targets:
                    targets[identity] = reference(
                        d["media"][seg["run"]]["sourcePath"], seg["anchor"]
                    )
                timestamp, target = targets[identity]
                group = frames[seg["offset"] : seg["offset"] + seg["count"]]
                errors = [float(np.abs(f - target).mean()) for _, f in group]
                pos = int(np.argmin(errors))
                t = group[pos][0]
                word = seg["word"] + lag / 22050
                a, b = seg["sourceEvent"]
                keep = max(0, min(b, seg["start"] + seg["count"] / 30) - max(a, seg["start"])) / (
                    b - a
                )
                record = dict(
                    file=file["name"],
                    term=seg["term"],
                    word=word,
                    closest=t,
                    mae=errors[pos],
                    sourceTime=timestamp,
                    lag=lag,
                    audioCorr=corr,
                    kept=keep,
                    deltaMs=round(1000 * (t - word)),
                )
                records.append(record)
                print(
                    path.stem,
                    seg["term"],
                    record["deltaMs"],
                    round(record["mae"], 2),
                    round(keep, 2),
                    lag,
                    round(corr, 3),
                )
                page.append(
                    f"<div><b>{seg['term']}</b>　{record['deltaMs']:+d} 毫秒　原事件区间保留 {keep:.0%}　"
                )
                for label, at in [("听词起点", word), ("看最近帧", t)]:
                    page.append(
                        f"""<button onclick="const v=this.closest('section').querySelector('video');v.pause();v.currentTime={at}">{label} {at:.3f} 秒</button>"""
                    )
                page.append(
                    f"</div><small>原帧 {timestamp:.3f} 秒 · 灰度平均绝对差 {errors[pos]:.2f} · 音频相关 {corr:.3f}</small>"
                )
            page.append("</section>")
    readings = []
    for name in ("readability-2.json", "readability.json", "readability-4.json"):
        path = folder / name
        if path.exists():
            assert digest(path) == path.with_suffix(".json.sha256").read_text()
            readings.append(json.loads(path.read_bytes()))
    if len(readings) == 3:
        longest = runpy.run_path(str(Path(__file__).with_name("check-shot-readability.py")))[
            "longest"
        ]
        page.append(
            "<section><h2>奖励提示 · 连续读出海鲈鱼+1 的最长帧数</h2>30 帧每秒。每个倍率都读取同一块区域。合并仅取同帧任一路读对，不跨帧补字。"
        )
        for name in readings[0]["results"]:
            runs = [r["results"][name] for r in readings]
            assert all(digest(folder / name) == r["sha"] for r in runs)
            sets = [r["fullFrames"] for r in runs]
            combined = sorted(set().union(*sets))
            values = [longest(a) for a in [*sets, combined]]
            page.append(
                f"<p>{LABEL[Path(name).stem.split('-')[1]]}　2 倍 {values[0]}　3 倍 {values[1]}　4 倍 {values[2]}　合并 {values[3]}</p>"
            )
        page.append("OCR 连续读到的时长不等于正常速度下人能看清的时长。</section>")
    out = folder / "audit.json"
    out.write_text(
        json.dumps(dict(version=1, input=digest(p), records=records), ensure_ascii=False),
        encoding="utf8",
    )
    out.with_suffix(".json.sha256").write_text(digest(out), encoding="ascii")
    (folder / "index.html").write_text("".join(page), encoding="utf8")


if __name__ == "__main__":
    audit(Path(sys.argv[1]))
