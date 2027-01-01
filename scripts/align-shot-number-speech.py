"""T01: compare a total and a change claim on the same rendered frames, with local narration."""

import asyncio
import hashlib
import json
import runpy
import sys
import wave
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.media_process import MediaOutputLimit, run_media_process

review = runpy.run_path(str(Path(__file__).with_name("review-shot-pickup-transitions.py")))
read, sha = review["read"], review["sha"]
correlate = review["module"]("align-shot-words")["correlate"]


def clock(line):
    start = line["text"].index(line["keyword"])
    words = {x["start"]: x["us"] for x in line["words"]}
    return words[start], words[start + len(line["keyword"])]


def claim(rows, event, kind, begin, end):
    target = event["expected"][-2:]
    old = str(int(target) - 1)
    valid = []
    other = []
    for x in rows:
        i = x["frame"] - event["lo"]
        if not 0 <= i < event["hi"] - event["lo"] or x["score"] < 0.9:
            continue
        if (
            x["right"]
            and x["right"] != target
            or kind == "change"
            and x["left"]
            and x["left"] != old
        ):
            other.append(i)
        if x["right"] == target and (kind == "total" or x["left"] == old):
            valid.append(i)
    # Full frame intervals inside the permitted word neighbourhood.
    allowed = [
        i
        for i in valid
        if i * 1000000 >= (begin - 500000) * 30 and (i + 1) * 1000000 <= (end + 1000000) * 30
    ]
    run = review["longest"](allowed)
    names = [j - event["lo"] for j in event["names"]]
    ordered = any(0 < j - i <= 45 for i in names for j in allowed)
    first = next(
        (i for i in allowed if i + 17 in allowed and all(i + k in allowed for k in range(18))), None
    )
    return dict(
        begin=begin,
        end=end,
        run=run,
        first=first,
        ordered=ordered,
        other=other,
        valid=valid,
        proxy=ordered and run >= 18,
    )


def frame_hash(path):
    h = hashlib.sha256()
    with av.open(str(path)) as f:
        n = 0
        for x in f.decode(video=0):
            assert x.pts * x.time_base * 30 == n
            h.update(x.to_ndarray(format="yuv420p").tobytes())
            n += 1
    assert n == 300
    return h.hexdigest()


async def mux(source, out, pcm):
    audio = out.with_suffix(".wav")
    with wave.open(str(audio), "wb") as w:
        w.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        w.writeframes(pcm.tobytes())
    cap = MediaOutputLimit(out.resolve(), 32 * 1024**2)
    args = [
        ".tools/ffmpeg/bin/ffmpeg.exe",
        "-nostdin",
        "-loglevel",
        "error",
        "-n",
        "-i",
        str(source),
        "-i",
        str(audio),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-ar",
        "16000",
        "-b:a",
        "64k",
        "-fs",
        str(cap.max_bytes),
        str(out),
    ]
    await run_media_process(args, CancellationContext("speech", 120), output_limit=cap)
    assert out.stat().st_size < cap.max_bytes
    with av.open(str(out)) as f:
        samples = []
        for x in f.decode(audio=0):
            assert x.sample_rate == 16000 and x.pts * x.time_base * 16000 == len(samples) * 1024
            samples.append(x.to_ndarray().flatten())
    track = np.concatenate(samples)
    assert len(pcm) <= len(track) < len(pcm) + 1024
    result = []
    for a, b in zip(np.split(track[: len(pcm)], 5), np.split(pcm, 5), strict=True):
        lag, score = correlate(a.astype(float), b.astype(float))
        assert abs(lag) <= 16 and score >= 0.97, (lag, score)
        result.append(dict(lag=lag, score=score))
    return result


async def main(page, voice, *folders):
    study = read(page / "review.json")
    assert study["plan"] == sha(page.parent / "plan.json")
    assert study["readback"] == [sha(f / "readback.json") for f in folders]
    rec = read(voice / "timing.json")
    assert rec["input"] == sha(voice / "lines.json")
    records = [read(f / "readback.json") for f in folders]
    out = Path(mkdtemp(dir=page.parent, prefix="spoken-"))
    print(out, flush=True)
    results = {}
    for key in ("normal", "slow"):
        source = page.parent / key / "video.mp4"
        variant = study["variants"][key]
        batch = next(t for t in records if key in t["inputs"])
        assert sha(source) == variant["meta"]["sha"] == batch["inputs"][key]
        frames = frame_hash(source)
        rows = [x for x in batch["rows"] if x["video"] == key]
        for kind in ("total", "change"):
            clips = []
            metrics = []
            for i, e in enumerate(variant["events"]):
                assert e["lo"] == i * 60 and e["hi"] == i * 60 + 60
                name = kind + e["expected"][-2:]
                line = rec["lines"][name]
                p = voice / (name + ".wav")
                assert sha(p) == line["sha"]
                with wave.open(str(p)) as w:
                    assert (
                        w.getframerate() == 16000
                        and w.getnchannels() == 1
                        and w.getsampwidth() == 2
                    )
                    a = np.frombuffer(w.readframes(w.getnframes()), "<i2")
                assert len(a) >= 32000 and np.max(abs(a[31680:].astype(int))) < 250
                clips.append(a[:32000])
                metrics.append(dict(text=line["text"], **claim(rows, e, kind, *clock(line))))
            label = key + "-" + kind
            path = out / (label + ".mp4")
            sync = await mux(source, path, np.concatenate(clips))
            assert frame_hash(path) == frames
            print(
                label,
                [(m["run"], m["other"]) for m in metrics],
                min(t["score"] for t in sync),
                flush=True,
            )
            results[label] = dict(sha=sha(path), frames=frames, metrics=metrics, sync=sync)
    review["r"]["lib"]["save"](
        out / "report.json",
        dict(
            schemaVersion=1,
            review=sha(page / "review.json"),
            timing=sha(voice / "timing.json"),
            results=results,
        ),
    )
    (out / "index.html").write_text(
        HTML.replace("DATA", json.dumps(results, ensure_ascii=False)), encoding="utf8"
    )


HTML = """<!doctype html><meta charset="utf-8"><title>报总数和报变化 · 听读对照</title>
<style>body{background:#111c28;color:#f1f6fb;font:16px/1.6 system-ui;max-width:960px;margin:16px auto}video{width:100%;max-height:52vh}button{font:inherit;border:none;background:#284055;color:inherit;border-radius:6px;margin:3px;padding:8px;cursor:pointer}.active{background:#176c67}small{color:#c5d5e3}section button{display:block;width:100%;text-align:left}</style>
<h2>报总数和报变化 · 听读对照</h2><nav></nav><video controls playsinline></video>
<small>每段两秒，点击下方一句从该段开头听。时间取本机语音事件。连续 18 帧约为 0.6 秒，异读需另查。五次独立拾取，非连续剧情。</small><section></section>
<script>const data=DATA,v=document.querySelector('video'),list=document.querySelector('section');
for(const [k,d] of Object.entries(data)){
let b=document.createElement('button');b.textContent=(k.startsWith('normal')?'原速':'半速')+' · '+(k.endsWith('total')?'报总数':'报变化');document.querySelector('nav').append(b);
b.onclick=()=>{document.querySelectorAll('nav button').forEach(t=>t.classList.toggle('active',t===b));v.src=k+'.mp4';list.replaceChildren();
d.metrics.forEach((m,i)=>{let t=document.createElement('button');t.textContent=(i+1)+'　'+m.text+'　词音 '+(m.begin/1e6).toFixed(2)+'–'+(m.end/1e6).toFixed(2)+' 秒　连续 '+m.run+' 帧'+(m.other.length?'　另有 '+m.other.length+' 帧异读':'');t.onclick=()=>{v.currentTime=2*i;v.play()};list.append(t)})}}
document.querySelector('nav button').click()</script>"""

if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
