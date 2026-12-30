"""Display the top ten from isolated offline caption scoring, with evidence and keyword context."""

import json
import runpy
import sys
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("contrast-shot-trailer.py")))
read, sha = s["verify"], s["lib"]["sha"]


def main(root):
    facts, contrast, review, gaps = [
        base / (name + ".json")
        for base, name in zip(
            [root, *root.parents[:3]], ["facts", "contrast", "review", "gaps"], strict=True
        )
    ]
    f, c, r, g = map(read, (facts, contrast, review, gaps))
    assert (f["source"], c["source"], r["gaps"]) == (sha(contrast), sha(review), sha(gaps))
    project = next(Path(x["project"]) for x in g["runs"] if x["run"] == r["run"])
    media = project / "runs" / r["run"] / "media"
    events = r["events"]
    seen = set()
    for i in {i for m in f["modes"].values() for top in m["top"] for i in top}:
        e = events[i]
        for frame in e["frames"]:
            p = media / frame["path"]
            assert sha(p) == frame["sha256"]
            frame["url"] = p.resolve().as_uri()
            seen.add(p)
    data = dict(
        events=events,
        queries=[x["query"].removeprefix("query: ") for x in c["rows"]],
        best=f["best"],
        tops={k: v["top"] for k, v in f["modes"].items()},
    )
    page = """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>暖暖 · 三种文本排序</title>
 <style>body{background:#f2f6fa;color:#192a42;font:16px/1.65 system-ui;margin:2% auto;width:94%;max-width:1250px}header{background:#f2f6fa;position:sticky;top:0;padding:10px 0}button,select{max-width:100%;padding:8px;font-size:16px}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(305px,1fr));gap:14px}article{padding:16px;background:white;border-radius:12px}img{width:100%}a{color:#154c85}small{color:#475569}b{color:#993e22}</style>
 <h1>同一段画面，三种文字排序</h1><p>仅供诊断。前十条是成对的测试说法，最后五条来自暖暖稿。每次选一句，比较同一名次的画面。点击图片查看大图。<b>分析未完成，不能据此选入成片。</b></p>
 <header><select id="query" aria-label="查询"></select> <button id="prev">上一名</button> <span id="rank"></span> <button id="next">下一名</button></header><main></main>
 <script>
 const d=PAYLOAD, sel=document.querySelector('#query'), panel=document.querySelector('main')
 d.queries.forEach((q,i)=>sel.add(new Option((i<10?'对照 '+(1+Math.floor(i/2))+(i%2?'乙':'甲'):'稿子 '+[19,20,22,23,30][i-10])+' · '+q)))
 let rank=0
 function show(){
 const q=sel.selectedIndex
 panel.replaceChildren()
 document.querySelector('#rank').textContent=(rank+1)+' / 10'
 document.querySelector('#prev').disabled=rank===0
 document.querySelector('#next').disabled=rank===9
 for(const [key,label] of Object.entries({event:'整段描述',max:'单句最高分',mean:'单句平均分'})){
 const i=d.tops[key][q][rank], e=d.events[i], a=document.createElement('article')
 panel.append(a)
 function add(tag,text){const x=document.createElement(tag);x.textContent=text;a.append(x);return x}
 add('h2',label)
 add('small',(e.start/1e6).toFixed(3)+'–'+(e.end/1e6).toFixed(3)+' 秒 · 事件 '+i)
 const im=document.createElement('img'),link=add('a','')
 link.append(im)
 function pick(frame){im.src=link.href=frame.url;im.alt=(frame.sourceUs/1e6).toFixed(3)+' 秒'}
 pick(e.frames[Math.floor(e.frames.length/2)])
 add('div','查看关联帧')
 e.frames.forEach((frame,j)=>add('button',String(j+1)).onclick=()=>pick(frame))
 add('p','这段里单句得分最高的是')
 add('b',e.facts[d.best[q][i]])
 const more=add('details',''),summary=document.createElement('summary')
 summary.textContent='展开完整描述';more.append(summary,document.createTextNode(e.facts.join(' ')))
 }}
 sel.onchange=()=>{rank=0;show()}
 document.querySelector('#prev').onclick=()=>{rank--;show()}
 document.querySelector('#next').onclick=()=>{rank++;show()}
 sel.selectedIndex=11;show()</script></html>"""
    (root / "index.html").write_text(
        page.replace("PAYLOAD", json.dumps(data, ensure_ascii=False).replace("<", r"\u003c")),
        encoding="utf8",
    )
    print(len(seen))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
