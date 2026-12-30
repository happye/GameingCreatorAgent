"""Review high lane gains and regressions against the low lane export."""

import json
import runpy
import sys
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read, sha = s["read"], s["sha"]


def main(root):
    report = read(root / "dense.json")
    parent = root.parent
    assert report["source"] == sha(parent / "report.json")
    d = read(parent / "report.json")
    peer = parent.parents[1]
    assert sha(peer / "town.json") == d["base"]
    prev = read(peer / "town-export.json")
    first = Path(prev["file"])
    second = parent / "town.mp4"
    assert sha(first) == prev["sha"] and sha(second) == d["video"]
    evidence = read(parent.parent / "results.json")
    assert sha(parent.parent / "results.json") == d["source"]
    old = next(x for x in evidence["results"]["town"]["rows"] if x["frame"] == 5318)
    old["hits"] = dict(
        before=old["hits"][d["old"][22]],
        after=next((v for _, i, v in d["after"]["new"]["over"] if i == 5318), None),
    )
    items = [old, *sorted(report["rows"], key=lambda x: -max(x["hits"].values()))]
    html = """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>字幕移到上方后</title>
 <style>body{max-width:1380px;margin:3% auto;width:94%;background:#101927;color:#e3ecf8;font:17px/1.65 system-ui}main{display:flex;gap:10px;flex-wrap:wrap}article{flex:1;min-width:320px}video{width:100%;display:block}button,select{padding:8px;color:white;background:#223b51;border:1px solid #637e96}a{color:#81dfc8}</style>
 <h1>心动小镇 · 字幕移到上方后</h1>
 <p>先看第 23 句能否读清原片的宣传文字，再看第 1 句换装菜单有没有被挡住。第一个选项是发现问题的时刻，其余 75 帧都没有参与选位。</p>
 <select id="pick"></select> <button id="menu">看换装菜单</button> <button id="last">看宣传文字</button> <button id="prev">上一帧</button> <button id="next">下一帧</button>
 <main><article>沿用低位<video muted preload="auto"></video><a>播放附近 3 秒</a></article><article>三档都碰到文字时再上移<video muted preload="auto"></video><a>播放附近 3 秒</a></article></main>
 <p id="stats"></p><p>相交指字幕笔画覆盖识别框至少 12 像素。第 1 句 38 帧中从 1 帧增到 3 帧，第 4 句 15 帧均未触发，第 23 句 22 帧从 4 帧降到 0 帧。单帧改善不能代表整句改善。</p>
 <script>
 const clips=URLS,data=DATA,sel=document.getElementById('pick'),vs=[...document.querySelectorAll('video')]
 data.forEach(d=>sel.add(new Option('第 '+d.line+' 句 · '+(d.frame/30).toFixed(2)+' 秒 · 帧 '+d.frame)))
 vs.forEach((v,i)=>v.src=clips[i])
 function show(){const d=data[sel.selectedIndex],t=d.frame/30
 vs.forEach((v,i)=>{v.currentTime=t+.005;v.nextElementSibling.href=clips[i]+'#t='+Math.max(t-1.5,0)+','+(t+1.5)})
 document.getElementById('stats').textContent='识别框相交像素 · 低位 '+d.hits.before+'，上移后 '+(d.hits.after??'少于 12')}
 sel.onchange=show
 for(const [key,j] of [['menu',281],['last',5318]])document.getElementById(key).onclick=()=>{sel.selectedIndex=data.findIndex(d=>d.frame===j);show()}
 for(const k of ['prev','next'])document.getElementById(k).onclick=()=>{sel.selectedIndex=(sel.selectedIndex+data.length+(k==='prev'?-1:1))%data.length;show()}
 show()</script></html>"""
    rows = [{k: r[k] for k in ("line", "frame", "hits")} for r in items]
    (root / "index.html").write_text(
        html.replace("URLS", json.dumps([p.resolve().as_uri() for p in (first, second)])).replace(
            "DATA", json.dumps(rows)
        ),
        encoding="utf8",
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
