"""Local R03 review page. Compare the same final clause, query evidence and actual rendered tail."""

import json
import runpy
import sys
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))
PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>招待好友 · 选镜复盘</title><style>
*{box-sizing:border-box}body{margin:auto;padding:20px;max-width:1240px;background:#f5f7fb;color:#182d42;font:16px/1.6 system-ui}h1{font-size:28px;margin:5px 0}h2{font-size:19px;margin:6px 0}
.tag{font-weight:bold;color:#07695c}main{display:grid;grid-template-columns:1.8fr 1fr;gap:18px}section,aside{background:white;border:1px solid #dbe3ee;border-radius:16px;padding:16px}
video{background:#102438;width:100%;display:block}button{font:inherit;cursor:pointer;border:1px solid #c1d2df;background:#fff;color:#243d58;padding:7px 10px;margin:3px 3px 6px 0;border-radius:8px}
[aria-pressed=true]{background:#0d594f;color:white}small{color:#506176}nav{margin:5px 0}
table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{text-align:left;padding:6px;border-bottom:1px solid #e3e8f1}p{margin:8px 0}#evidence{background:#edf6f4;padding:10px;border-radius:8px;font-size:15px}
@media(max-width:880px){main{grid-template-columns:1fr}body{padding:8px}}</style>
<header><span class="tag">心动小镇　·　原稿选镜实验</span>
<h1>说到“招待好友”，观众看到了什么？</h1><p id="line"></p></header>
<main><section><nav></nav><video controls playsinline></video><div id="seek"></div>
<strong id="state"></strong><p id="detail"></p><small>三个版本沿用相同口播和前两镜。最后 37 帧来自自动回查。切换保留当前播放位置。</small></section>
<aside><h2>原稿如何找到这一镜</h2>
<p>先按原句检索，再筛出同时提到食物、另一人和持物动作的描述。已有描述只记录了交接之后的画面。</p><div id="evidence"></div>
<h2>回到哪里开始剪？</h2><table><thead><tr><th>起点</th><th>差几帧</th><th>混入前镜</th></tr></thead><tbody></tbody></table>
<small>以逐帧核对的交接起点为零。正数表示开头被截去，负数表示提前。该样例的切镜点恰好落在递盘开始处。</small></aside></main>
<script>
const d=DATA,v=document.querySelector('video'),nav=document.querySelector('nav')
let offset=120.1/30,playing=false
document.querySelector('#line').textContent=d.line
function btn(root,name,fn){const b=document.createElement('button');b.textContent=name;b.onclick=fn;root.append(b)}
function select(i){
 if(v.readyState>=1){offset=v.currentTime;playing=!v.paused}
 const x=d.clips[i]
 v.onloadedmetadata=()=>{v.currentTime=offset;if(playing)v.play().catch(()=>{})}
 v.src='../'+x.file
 document.querySelector('#evidence').textContent=x.fact
 document.querySelector('#state').textContent=x.full?'原片覆盖了交接动作':'原片没有覆盖交接动作'
 document.querySelector('#detail').textContent=x.note+'　'+Object.entries(x.frames).map(([k,n])=>k+' #'+n).join('　')
 Array.from(nav.children).forEach((b,j)=>b.setAttribute('aria-pressed',i===j))
}
d.clips.forEach((x,i)=>btn(nav,x.name,()=>select(i)))
for(const [name,n] of [['从头看',0],['美食',120],['招待',131],['好友',140]])btn(document.querySelector('#seek'),name,()=>{v.pause();v.currentTime=(n+.1)/30})
for(const [k,label] of [['event','事件开始'],['500','提前半秒'],['1000','提前一秒'],['1500','提前一秒半'],['2000','提前两秒'],['cut2s','回到切镜点']]){
 const x=d.metrics[k], tr=document.createElement('tr')
 for(const value of [label,x.offset>0?'+'+x.offset:x.offset,x.beforeCut]){const td=document.createElement('td');td.textContent=value;tr.append(td)}
 document.querySelector('tbody').append(tr)
}
select(2)</script></html>"""


def review(out):
    verified = s["read"](out / "verify.json")
    trial = s["read"](out.parent / "trial.json")
    lead = s["read"](out.parents[1] / "lead.json")
    recall = s["read"](out.parents[2] / "recall.json")
    assert verified["parent"] == s["sha"](out.parent / "trial.json")
    assert trial["parent"] == s["sha"](out.parents[1] / "lead.json")
    assert lead["recall"] == s["sha"](out.parents[2] / "recall.json")
    items = []
    for f, name, note in zip(
        trial["files"],
        ("原排序回查", "筛选后原速", "筛选后慢起"),
        ("宣传片中的单人用餐。", "实机片中的两人交接餐盘。", "实机片中，递盘前段用一半速度播放。"),
        strict=True,
    ):
        assert s["sha"](out.parent / f["name"]) == f["sha"]
        event = f["layout"][-1]["event"]
        row = verified["rows"][f["name"]]
        rank, e = next(
            (i, x) for i, x in enumerate(recall["plans"]["script-E"], 1) if x["key"] == event
        )
        fact = f"原列表第 {rank} 项 · {e['start'] / 1e6:.3f} 秒　" + "".join(e["facts"])
        items.append(
            dict(
                name=name,
                note=note,
                file=f["name"],
                full=row["full"],
                frames=row["spoken"],
                fact=fact,
            )
        )
    data = dict(
        line=trial["query"],
        clips=items,
        metrics=verified["ranks"]["script-E-handoff"][0]["metrics"],
    )
    (out / "index.html").write_text(
        PAGE.replace("DATA", json.dumps(data, ensure_ascii=False).replace("<", "\\u003c")),
        encoding="utf8",
    )


if __name__ == "__main__":
    review(Path(sys.argv[1]))
