"""Inspect local V04 fixed-frame evidence, claims and contradictions without network access."""

import json
import runpy
import sys
from pathlib import Path

m = runpy.run_path(str(Path(__file__).with_name("score-shot-local-verdicts.py")))
s = m["s"]

PAGE = """<!doctype html><html lang="zh-CN"><meta charset="UTF-8"><title>原字和判断对照</title>
<style>body{background:#f4f5f8;color:#18253b;font:16px/1.6 system-ui;max-width:1160px;margin:auto;padding:0 16px}
header{background:#f4f5f8;position:sticky;top:0;border-bottom:1px solid #c0cad9;padding:12px 0}button,select{font:inherit;color:inherit;background:white;border:1px solid #8195ad;padding:5px 12px;border-radius:6px}
article{display:grid;grid-template-columns:minmax(270px, 45%) auto;gap:22px;margin:14px 0;background:white;padding:12px;border-radius:10px;align-items:center}
img{width:100%;display:block}strong{color:#a53615}summary{cursor:pointer}#stats{display:block;margin-top:8px;color:#37506e}h1{font-size:25px;margin-bottom:0}
@media(max-width:740px){article{grid-template-columns:1fr}header{position:static}}</style>
<h1>画面上的数值和模型的判断一致吗？</h1>
<p>同一批 24 个画面。左图可点开查看原尺寸。第一种提问只让模型抄写，第二种还给出待核数值。程序用抄下的整数逐位核对。横线表示看不清或没有读数。</p>
<header><select aria-label="轮次"><option>第一轮</option><option>第二轮</option><option>第三轮</option><option>第一轮倒序</option></select>
<button>只看有问题的画面</button><span id="stats"></span></header><main></main>
<script>const data=DATA_HERE, selector=document.querySelector('select'), button=document.querySelector('button')
let filtered=false
function draw(){
 const items=data[selector.selectedIndex]
 const errors=items.filter(x=>x.bad)
 const visible=filtered?errors:items
 document.querySelector('#stats').textContent='共 '+items.length+' 帧，读错、判断错或格式无效 '+errors.length+' 帧。当前显示 '+visible.length+' 帧。'
 document.querySelector('main').innerHTML=visible.map(x=>`<article><a href="${x.image}"><img alt="第 ${x.frame} 帧数字栏" src="${x.image}"></a><div><b>第 ${x.frame} 帧　待核 ${x.claim}　参考 ${x.truth??'—'}（${x.expected}）</b>
 <div>先抄原字　${x.read}　程序比对　${x.blind}</div><div>给出待核数值　${x.verify}　模型判断　${x.answer}</div>
 <div>根据第二次抄写比对　${x.checked}</div><strong>${x.bad}</strong></div></article>`).join('')
 button.textContent=filtered?'显示全部画面':'只看有问题的画面'
}
selector.onchange=draw;button.onclick=()=>{filtered=!filtered;draw()};draw()</script></html>"""


def show(root):
    plan = s["read"](root.parent / "plan.json")
    report = s["read"](root / "verdicts.json")
    assert report["plan"] == s["sha"](root.parent / "plan.json")
    images = {}
    for job in plan["jobs"].values():
        for item in job["images"]:
            image = Path(item["path"])
            assert s["sha"](image) == item["sha"]
            images[str(item["frame"])] = (
                image.resolve().relative_to(root.resolve(), walk_up=True).as_posix()
            )
    pages = []
    for n in range(4):
        rows = []
        group = report["rounds"][str(n)]
        for k in sorted(group["read"], key=int):
            first = group["read"][k]
            second = group["verify"][k]
            a, b = first["result"], second["result"]
            why = []
            if not a or not b:
                why.append("格式无效")
            if any(x and x["value"] != first["truth"] for x in (a, b)):
                why.append("抄写和画面不符")
            if b and b["answer"] != b["observed"]:
                why.append("判断和抄写矛盾")

            def display(row, field):
                if not row:
                    return "无效"
                return row[field] if row[field] is not None else "—"

            rows.append(
                dict(
                    image=images[k],
                    frame=k,
                    claim=first["claim"],
                    truth=first["truth"],
                    expected=first["expected"],
                    read=display(a, "value"),
                    blind=display(a, "answer"),
                    verify=display(b, "value"),
                    answer=display(b, "answer"),
                    checked=display(b, "observed"),
                    bad="，".join(why),
                )
            )
        pages.append(rows)
    html = PAGE.replace("DATA_HERE", json.dumps(pages, ensure_ascii=False).replace("<", "\\u003c"))
    target = root / "index.html"
    target.write_text(html, encoding="utf8")
    print(target)


if __name__ == "__main__":
    show(Path(sys.argv[1]))
