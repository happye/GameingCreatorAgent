"""View two-vocabulary timing comparisons and disputed source frames locally."""

import json
import runpy
import sys
from pathlib import Path

m = runpy.run_path(str(Path(__file__).with_name("check-shot-garden-motion.py")))
s = m["s"]
NAMES = {
    "middle": "事件中点",
    "align": "按词音起点",
    "protect": "优先动作完整",
    "reverse": "反序对照",
    "gap0": "均分动作间隔",
    "gap6": "烹饪调晚六帧",
}

PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>园艺和烹饪 · 六版词画对照</title>
<style>body{max-width:1000px;margin:auto;background:#101827;color:#eff5ff;font:16px/1.6 system-ui;padding:16px}video{width:100%;max-height:59vh;background:black}button{padding:7px 10px;margin:4px 5px 4px 0;font:inherit;color:inherit;background:#283953;border:0;border-radius:7px}button[aria-pressed=true]{color:#183448;background:#90ead2}small{color:#b7c9e1}h1{font-size:22px;margin:0 0 8px}</style>
<h1>园艺与烹饪 · 同一段口播，六种剪法</h1><nav></nav><video controls playsinline></video><div id="seek"></div><p id="note"></p>
<small>正数表示画面比词音晚。未找到指定画面时不按相邻帧推算命中。区间完整仅表示两端均保留，不代表已看清具体动作。两个变速版均有三帧与相邻帧难以区分。</small>
<script>
const entries=DATA, v=document.querySelector("video"),nav=document.querySelector('nav')
let t=0,play=false
function go(i){
 if(v.readyState>=1){t=v.currentTime;play=!v.paused}
 v.onloadedmetadata=()=>{v.currentTime=t;if(play)v.play().catch(()=>{})}
 v.src=entries[i].url
 document.querySelector('#note').textContent=entries[i].description
 Array.from(nav.children).forEach((b,j)=>b.setAttribute('aria-pressed',i===j))
}
function add(parent,name,fn){const b=document.createElement('button');b.textContent=name;b.onclick=fn;parent.append(b)}
entries.forEach((d,i)=>add(nav,d.name,()=>go(i)))
for(const [n,label] of [[25,'园艺'],[66,'烹饪'],[120,'美食'],[140,'好友']])add(document.querySelector('#seek'),label,()=>{v.pause();v.currentTime=(n+.1)/30})
go(0)</script></html>"""


def review(folder, previous=None):
    trace = s["read"](folder / "trace.json")
    assert trace["parent"] == s["sha"](folder.parent / "sync.json")
    items = []
    page = PAGE
    names = NAMES
    if previous:
        base = s["read"](previous / "trace.json")
        assert base["parent"] == s["sha"](previous.parent / "sync.json")
        assert (
            m["w"]["checked"](previous.parent / "sync.json")["parent"]
            == m["w"]["checked"](folder.parent / "sync.json")["parent"]
        )
        names = {"serve1": "三镜按词位", "serve0": "三镜原速交接", "gap0": "两镜对照"}
        page = (
            page.replace("六版词画对照", "交接餐盘")
            .replace("六种剪法", "三种剪法")
            .replace(
                "两个变速版均有三帧与相邻帧难以区分。",
                "两镜版没有交接画面。厨房段有相邻帧难以区分，三镜版各一帧，两镜版三帧。",
            )
            .replace("[140,'好友']", "[131,'招待'],[140,'好友']")
        )
    for key, label in names.items():
        name = "garden-" + key + ".mp4"
        if previous and key == "gap0":
            x = base["report"][name]
            path = previous.parent / name
        else:
            x = trace["report"][name]
            path = (
                folder.parent if key.startswith(("gap", "serve")) else folder.parent.parent
            ) / name
        assert s["sha"](path) == x["sha"]
        text = []
        for seg in x["segments"]:
            status = f"{seg['deltaMs']:+} 毫秒" if seg["exact"] else "未命中指定帧"
            extent = "区间完整" if seg["full"] else "区间不完整"
            text.append(f"{seg['term']}　{status}，{extent}")
        items.append(
            dict(
                name=label,
                url=path.resolve().relative_to(folder.resolve(), walk_up=True).as_posix(),
                description="　·　".join(text),
            )
        )
    (folder / "index.html").write_text(
        page.replace("DATA", json.dumps(items, ensure_ascii=False)), encoding="utf8"
    )


if __name__ == "__main__":
    review(*map(Path, sys.argv[1:]))
