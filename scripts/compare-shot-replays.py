"""Compare visible conflicts and source reuse, with a local synchronized review player."""

import json
import runpy
import sys
from itertools import groupby
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))
LABELS = ("原速预告", "跟随慢放", "原速回放", "移窗回放")
PAGE = """<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><title>数字口播 · 四版对照</title>
<style>body{background:#101725;color:#e9eff9;margin:auto;max-width:1050px;font:16px/1.55 system-ui;padding:16px}
h1{font-size:23px;margin:0 0 10px}video{display:block;width:100%;background:black;max-height:60vh}button{font:inherit;background:#2b3b54;color:white;padding:7px 12px;margin:4px 5px 4px 0;border:1px solid transparent;border-radius:7px}
button[aria-pressed=true]{background:#b5ece2;color:#0c2940}button:hover{border-color:#8aaaae}small{color:#b3c7da}div{margin:8px 0}</style>
<h1>同一段口播，四种剪法</h1><nav></nav><video controls playsinline preload="auto"></video><div id="seek"></div><div id="note"></div>
<small>切换版本保留播放位置。冲突只统计伤害数字露出时，原数字栏和定格窗同时可见且读数不同的帧。没有参考的画面单列。回放可能再次出现同一动作。</small>
<script>
const data=ITEMS, v=document.querySelector('video'), nav=document.querySelector('nav')
let current=0,offset=0, resume=false
function change(i){
 if(v.readyState>=1){offset=v.currentTime;resume=!v.paused}
 current=i
 const x=data[i]
 v.src=x.url
 v.onloadedmetadata=()=>{v.currentTime=Math.min(v.duration,offset);if(resume)v.play().catch(()=>{})}
 Array.from(nav.children).forEach((b,j)=>b.setAttribute('aria-pressed',j===i))
 document.querySelector('#note').textContent='同时出现不同读数 '+x.conflicts+' 帧 · 原数字栏被定格窗盖住 '+x.covered+' 帧 · 未覆盖且缺参考 '+x.unknown+' 帧 · 同一源帧最长连续显示 '+x.hold+' 帧'
}
function add(root,label,fn){const b=document.createElement('button');b.textContent=label;b.onclick=fn;root.append(b)}
data.forEach((x,i)=>add(nav,x.label,()=>change(i)))
for (const [frame,label] of [[30,'六连击'],[73,'第一个伤害值'],[154,'十二连击'],[202,'第二个伤害值']])add(document.querySelector('#seek'),label,()=>{v.pause();v.currentTime=(frame+0.25)/30})
change(0)</script></html>"""


def review(ref, *folders):
    truth = {
        int(i): v
        for group in s["read"](ref / "bind.json")["references"].values()
        for i, v in group.items()
        if int(i) > 326
    }
    out = Path(mkdtemp(dir=folders[0].parent, prefix="compare-replay-"))
    items = []
    for label, folder in zip(LABELS, folders, strict=True):
        data = s["read"](folder / "inset.json")
        assert data["parent"] == s["sha"](out.parent / "onset.json")
        assert data["sha"] == s["sha"](folder / "inset.mp4")
        counts = dict(conflicts=0, covered=0, unknown=0, same=0)
        sequence = []
        for p in data["plans"]:
            sequence.extend(p["frames"])
            left, top = p.get("panelPosition", [32, 32])
            x, y, w, h = p["box"]
            covers = (
                left <= x * 2 / 3
                and top <= y * 2 / 3
                and left + 338 >= (x + w) * 2 / 3
                and top + 174 >= (y + h) * 2 / 3
            )
            for i in p["frames"][p["start"] : p["speechEnd"]]:
                key = (
                    "covered"
                    if covers
                    else "unknown"
                    if i not in truth
                    else "same"
                    if truth[i] == p["value"]
                    else "conflicts"
                )
                counts[key] += 1
        assert sum(counts.values()) == 91 and len(sequence) == 270
        hold = max(len(list(g)) for _, g in groupby(sequence))
        items.append(
            dict(
                label=label,
                url="../" + folder.name + "/inset.mp4",
                parent=s["sha"](folder / "inset.json"),
                hold=hold,
                unique=len(set(sequence)),
                **counts,
            )
        )
        print(label, counts, hold, len(set(sequence)))
    s["s"]["lib"]["save"](
        out / "compare.json",
        dict(schemaVersion=1, reference=s["sha"](ref / "bind.json"), items=items),
    )
    (out / "index.html").write_text(
        PAGE.replace("ITEMS", json.dumps(items, ensure_ascii=False)), encoding="utf8"
    )
    print(out)


if __name__ == "__main__":
    review(*map(Path, sys.argv[1:]))
