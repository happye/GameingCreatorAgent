"""T01. Switch between exports while keeping the same local audio clock."""

import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))
PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>念到数字时，画面跟得上吗？</title>
<style>body{background:#0c1523;color:#e5eef9;max-width:980px;margin:auto;padding:2vh 3vw;font:16px/1.55 system-ui}
header,section{display:flex;gap:9px;flex-wrap:wrap;align-items:center}button{background:#1b2f47;color:white;padding:10px 16px;border-radius:6px;border:0;font:inherit;cursor:pointer}button[aria-pressed=true]{background:#9aefd6;color:#10242e;font-weight:bold}button:hover{outline:1px solid white}h1{font-size:clamp(22px,3vw,32px)}video{background:black;width:100%;max-height:56vh;margin:16px 0 6px}p,small{color:#b7c9dc}mark{background:#9aefd6;color:#082e29}#meter{height:10px;background:#324862;position:relative;margin:14px 0}#meter span{height:100%;position:absolute;background:#33afa0}#bar{height:20px;position:absolute;background:white;top:-5px;width:3px}b{color:#a6f1df}#line{font-size:20px}#caption{min-height:3em}</style>
<h1>念到数字时，画面跟得上吗？</h1><header id="arms"></header>
<video id="clip" controls playsinline preload="auto"></video>
<div id="meter"><i id="bar"></i></div>
<div id="line"></div><p id="caption"></p>
<section><button id="first">听第一句</button><button id="second">听第二句</button><button id="prev">上一帧</button><button id="next">下一帧</button><small id="clock"></small></section>
<p>四版共用本机慧慧口播。绿色区间是念出数值的时间。切换版本保留播放位置。覆盖帧数按原片可见区间计算，不代表观众已看清。</p>
<script>
const {tracks,words}=DATA,el=id=>document.getElementById(id),v=el('clip')
let active=0
for(const [i,t] of tracks.entries()){let b=document.createElement("button");b.textContent=t.name;b.onclick=()=>select(i);el("arms").append(b)}
for(const w of words){let s=document.createElement('span');s.style.left=w.a/2.7+'%';s.style.width=(w.b-w.a)/2.7+'%';el("meter").prepend(s)}
function refresh(){
 const j=Math.min(269,Math.floor(v.currentTime*30+.00001)),w=j<words[1].offset?words[0]:words[1]
 el('line').innerHTML=j>=w.a&&j<w.b?w.text.replace(w.term,'<mark>'+w.term+'</mark>'):w.text
 el('bar').style.left=j/2.7+'%'
 el('clock').textContent=(j+1)+' / 270 帧 · '+v.currentTime.toFixed(2)+' 秒'
}
function select(i){
 const t=tracks[i],time=v.ended?0:v.currentTime,play=!v.paused
 active=i;v.pause();v.onloadedmetadata=()=>{v.currentTime=time;if(play)v.play();refresh()}
 v.src=t.url
 el('caption').textContent=t.note
 ;[...el('arms').children].forEach((b,k)=>b.setAttribute("aria-pressed",i===k))
}
function seek(time,play){v.pause();v.currentTime=Math.max(0,Math.min(8.99,time));if(play)v.play()}
el("first").onclick=()=>seek(0,true);el("second").onclick=()=>seek(words[1].offset/30,true)
el("next").onclick=()=>seek(v.currentTime+1/30,false);el("prev").onclick=()=>seek(v.currentTime-1/30,false)
v.onseeked=refresh
function tick(){if(!v.paused)refresh();requestAnimationFrame(tick)}
select(0);tick()
</script></html>"""


def run(qc, check, dual=None):
    root = qc.parent
    inset = check.parent
    v = s["read"](root.parent / "voice.json")
    metrics = s["read"](qc / "qc.json")
    extra = s["read"](check / "check.json")
    assert extra["parent"] == s["sha"](inset / "inset.json") and inset.parent == root
    out = Path(mkdtemp(dir=root, prefix="listen-"))
    tracks = []
    names = ["居中", "首字对齐", "局部慢放", "定格回看"]
    for name, k in zip(names, ["center", "onset", "slow", "inset"], strict=True):
        path = (root if k != "inset" else inset) / f"{k}.mp4"
        record = s["read"](path.with_suffix(".json"))
        assert s["sha"](path) == record["sha"]
        if k == "inset":
            assert record["parent"] == s["sha"](root / "onset.json")
            note = f"主画面原速。说数字时，左上角显示对应原帧的局部截图，共 {len(extra['panels'])} 帧。定格截图不计入原画的持续时间。"
        else:
            assert record["voice"] == s["sha"](root.parent / "voice.json")
            x = metrics["results"][k]
            assert x["clip"] == record["sha"]
            a, b = x["coverage"]
            note = f"念数字时，第一句覆盖 {a['covered']}/{a['duration']} 帧，第二句覆盖 {b['covered']}/{b['duration']} 帧。"
            if k == "slow":
                note += "为了延长读数，主画面增加了 49 帧重复画面。"
        tracks.append(
            dict(name=name, note=note, url=path.resolve().relative_to(out, walk_up=True).as_posix())
        )
    if dual:
        report = s["read"](dual / "check.json")
        path = dual.parent / "inset.mp4"
        assert report["parent"] == s["sha"](path.with_suffix(".json"))
        record = s["read"](path.with_suffix(".json"))
        assert record["parent"] == s["sha"](root / "onset.json") and record["sha"] == s["sha"](path)
        for p in record["plans"]:
            assert p["nativeSha"] == s["sha"](dual.parent / f"{p['frame']}.yuv")
        note = "先展示本段连击结果，念到累计伤害再展开第二行。截图来自第 422、591 帧，比主画面提前 43、48 帧。连击数经目读校准，不能当作自动识别通过。"
        tracks.append(
            dict(
                name="分行预览",
                note=note,
                url=path.resolve().relative_to(out, walk_up=True).as_posix(),
            )
        )
    words = []
    offset = 0
    for r, p in zip(v["rows"], record["plans"], strict=True):
        words.append(
            dict(
                text=r["text"],
                term=r["term"],
                offset=offset,
                a=offset + p["start"],
                b=offset + p["stop"],
            )
        )
        offset += len(p["frames"])
    assert offset == 270
    (out / "index.html").write_text(
        PAGE.replace("四版共用", "各版共用").replace(
            "=DATA,",
            "=" + json.dumps(dict(tracks=tracks, words=words)).replace("<", "\\u003c") + ",",
        ),
        encoding="utf8",
    )
    print(out)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
