"""Inspect each sparse decision at its exact output frame, including cases left empty."""

import json
import os
import runpy
import sys
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("replay-shot-counter-gaps.py")))
read, sha = s["read"], s["sha"]


def main(dest, voice, *audits):
    report = read(dest / "comparison.json")
    assert report["audits"] == [sha(x / "audit.json") for x in audits]
    assert report["mapping"] == sha(dest.parent / "mapping.json")
    subset = read(dest.parent / "mapping.json")["frames"]
    spoken = read(voice / "report.json")
    methods = ["normal-total", "normal-change"]

    def link(p):
        return Path(os.path.relpath(p, dest)).as_posix()

    videos = []
    for key in methods:
        path = voice / (key + ".mp4")
        assert sha(path) == spoken["results"][key]["sha"]
        videos.append(link(path))
    rows = []
    for page in audits:
        result = read(page / "audit.json")
        root = page.parent
        assert sha(root / "mapping.json") == result["mapping"]
        mapping = read(root / "mapping.json")
        assert sha(root / "inputs.json") == mapping["input"]
        inputs = read(root / "inputs.json")
        assert inputs["video"] == sha(voice.parent / "normal" / "video.mp4")
        for j, i in enumerate(mapping["frames"]):
            p = root / f"native-{j}.png"
            assert sha(p) == inputs["frames"][str(j)]["images"]["native"]
            data = result["results"]
            base = data["phase"][str(i)]
            full = data["4b-native-6-forward-digits"][str(i)]
            final = report["sparse"][str(i)]
            raw = report["adjusted"][str(subset.index(i))] if i in subset else None
            ref = list(s["a"]["reference"](i))
            assert (i in report["flips"]) == (i in subset and raw != full)
            rows.append(
                dict(
                    frame=i,
                    image=link(p),
                    base=base,
                    full=full,
                    final=final,
                    raw=raw,
                    ref=ref,
                    selected=i in subset,
                    changed=i in report["flips"],
                    rejected=i in report["rejected"],
                    partial=ref[0] is not None and ref[1] is None,
                    issue=ref != final,
                )
            )
    assert len(rows) == len({x["frame"] for x in rows}) == 60
    rows.sort(key=lambda x: x["frame"])
    doc = dict(
        schemaVersion=1,
        comparison=sha(dest / "comparison.json"),
        spoken=sha(voice / "report.json"),
        rows=rows,
        videos=videos,
    )
    s["s"]["r"]["lib"]["save"](dest / "review.json", doc)
    (dest / "index.html").write_text(
        HTML.replace("DATA", json.dumps(doc, ensure_ascii=False).replace("<", r"\u003c")),
        encoding="utf8",
    )
    print(dest)


HTML = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>计数何时出现 · 缺读复看</title>
<style>body{background:#101928;color:#f2f7fa;font:16px/1.5 system-ui;margin:18px auto;max-width:1200px}main{display:grid;grid-template-columns:235px 1fr;gap:18px}aside{height:79vh;overflow:auto}button,select{font:inherit;padding:7px 12px;border:none;border-radius:5px;cursor:pointer;background:#26384e;color:inherit;margin:3px}aside button{display:block;text-align:left;width:95%}button.active{background:#146961}video{width:100%;max-height:44vh}img{display:block;width:100%}.foot{display:grid;grid-template-columns:1fr 1fr;gap:24px}td{padding:4px 10px;border-bottom:1px solid #354759}td:first-child,small{color:#bcd1e5}h2{margin:8px}#note{color:#ffd39c}@media(max-width:800px){main{grid-template-columns:175px 1fr}.foot{display:block}}</style>
<h2>计数何时出现 · 缺读复看</h2>
<select id="filter"><option value="selected">送去补读</option><option value="partial">右侧未出现</option><option value="changed">换批后改判</option><option value="issue">与开发参考不同</option><option value="all">所有图片</option></select><span id="count"></span>
<select id="track"><option>报总数</option><option>报变化</option></select><button id="play">从本镜开头听</button><button id="reset">回到选中帧</button>
<main><aside></aside><section><video controls playsinline></video><div class="foot"><div><h3></h3><img alt="模型原始输入"><small>裁图取自无声版的选中帧，放大显示。播放时裁图固定，视频会继续走。帧号从零开始。</small></div><div><table></table><div id="note"></div></div></div></section></main>
<script>
const data=DATA,$=q=>document.querySelector(q),v=$("video"),list=$("aside");let current;
function locate(play=false){if(!current)return;v.pause();v.currentTime=play?Math.floor(current.frame/60)*2:(current.frame+.5)/30;if(play)v.play()}
function draw(){
 let k=$("#filter").value,rows=data.rows.filter(x=>k==="all"||x[k]);$("#count").textContent=rows.length+" 张";v.pause();list.replaceChildren();current=null;$("section").hidden=!rows.length;
 rows.forEach((r,i)=>{let b=document.createElement("button");b.textContent="第 "+r.frame+" 帧"+(r.changed?" · 改判":r.issue?" · 待查":"");
 b.onclick=()=>{current=r;list.querySelectorAll("button").forEach(t=>t.classList.toggle("active",t===b));$("h3").textContent="第 "+r.frame+" 帧 · "+(r.frame/30).toFixed(3)+" 秒";$("img").src=r.image;
 $("table").replaceChildren();
 for(let [title,k] of [["开发参考","ref"],["整行与分栏","base"],["混排识别","full"],["只送缺项","raw"],["保留结果","final"]]){
 let tr=$("table").insertRow();tr.insertCell().textContent=title;tr.insertCell().textContent=k==="raw"&&!r.selected?"未送":r[k]?r[k].map(n=>n??"空").join(" → "):"格式错"}
 $("#note").textContent=(r.rejected?"与已有数字冲突或格式错，未采用。":"")+(r.partial?"右侧还没有可确认的数字。":"");locate()};list.append(b);if(!i)b.click()});list.scrollTop=0;
 for(let el of ["#play","#reset"])$(el).disabled=!rows.length}
function track(){v.src=data.videos[$("#track").selectedIndex];v.onloadedmetadata=()=>locate()}
$("#track").onchange=track;$("#filter").onchange=draw;$("#play").onclick=()=>locate(true);$("#reset").onclick=()=>locate();track();draw();
</script></html>"""
if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
