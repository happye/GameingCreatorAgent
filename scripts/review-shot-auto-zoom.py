"""Compare zoomed readback with the unmodified view. No cross-frame digit joining."""

import json
import runpy
import sys
from pathlib import Path

z = runpy.run_path(str(Path(__file__).with_name("auto-shot-zoom.py")))
sha = z["sha"]
read = z["read"]


def digits(row, side):
    return {
        x.strip()
        for k, res in row["ocr"].items()
        if k.startswith(side)
        for x in res["en-US"]
        if x.strip().isascii() and x.strip().isdigit() and len(x.strip()) == 2
    }


def summarize(rows):
    names = [r["frame"] for r in rows if r["name"]]
    pairs = set()
    conflicts = []
    for r in rows:
        if not any(0 < r["frame"] - n <= 45 for n in names):
            continue
        a, b = digits(r, "left"), digits(r, "right")
        if len(a) > 1 or len(b) > 1:
            conflicts.append(r["frame"])
        if len(a) == len(b) == 1:
            pairs.add((next(iter(a)), next(iter(b))))
    return dict(names=names, pairs=sorted(pairs), conflicts=conflicts)


def choice(base, trial):
    if base["conflicts"] or len(base["pairs"]) != 1:
        return "原片待核"
    if trial["conflicts"]:
        return "保留原片 · 数字冲突"
    if trial["pairs"] != base["pairs"]:
        return "保留原片 · 读数缺失或不同"
    return "可保留放大"


def main(root):
    readings = read(root / "reading.json")
    cases = read(root.parent / "trials.json")
    assert readings["source"] == sha(root.parent / "trials.json")
    keys = ["plain", "strong", "auto"]
    outputs = []
    for case in cases["results"]:
        clips = []
        for key in keys:
            entry = case["versions"][key]
            path = Path(entry["file"])
            assert sha(path) == entry["sha"]
            rows = [
                r for r in readings["rows"] if r["first"] == case["first"] and r["version"] == key
            ]
            assert [r["index"] for r in rows] == case["window"]
            for r in rows:
                for im in r["images"].values():
                    assert sha(root / im["path"]) == im["sha"]
            clips.append(dict(key=key, url=path.resolve().as_uri(), rows=rows, **summarize(rows)))
        decision = choice(clips[0], clips[2])
        print(case["first"], decision, [x["pairs"] for x in clips])
        outputs.append(
            dict(
                start=round(case["start"] / 90000, 3),
                seed=case["seed"],
                decision=decision,
                clips=clips,
            )
        )
    z["hud"]["lib"]["save"](
        root / "selection.json",
        dict(schemaVersion=1, input=sha(root / "reading.json"), results=outputs),
    )
    page = """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>放大后还能读清吗</title>
 <style>body{margin:3% auto;width:94%;max-width:1350px;background:#0d1726;color:#e7edf4;font:16px/1.6 system-ui}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:12px}article{padding:12px;border-radius:10px;background:#19283c}button,select{padding:9px;margin:4px;background:#28405e;color:white;border:1px solid #647b94}video,img{width:100%}strong{color:#65ead4}small{color:#c4d3e4}</style>
 <h1>放大后还能读清吗</h1><p>同一时刻，原构图和两种放大。选择拾取片段和时间，比较导出后实际读到的文字。播放时下方保留选定帧。黑色区域是已经裁掉的内容。数字按同一帧配对，不拼接不同帧。结论只用于本次试片。</p>
 <select id="shot" aria-label="片段"></select><strong></strong><p><button id="play">一起播放</button><button id="pause">暂停</button><span id="steps"></span></p>
 <main></main><p>物品名来自中文整行识别。计数左右各做三倍、五倍两次英文识别，保留两位数字。模板所在片段也在对照中。此处只检验同一原片，未独立验证。</p>
 <script>
 const data=DATAHERE,sel=document.querySelector('#shot'), panel=document.querySelector('main')
 const videos=()=>[...document.querySelectorAll('video')]
 function seek(j){
 videos().forEach((v,i)=>{v.pause();const row=data[sel.selectedIndex].clips[i].rows[j],box=v.parentNode
 v.currentTime=(row.frame+.3)/30;box.querySelector('img').src=row.images.line.path
 const num=k=>row.ocr[k]['en-US'].join(' ')||'—'
 box.querySelector('p').textContent=(row.frame/30).toFixed(1)+' 秒 · 整行 · '+(row.ocr.line['zh-Hans-CN'].join(' ')||'未读到')
 box.querySelector('small').textContent='左 '+num('left3')+' / '+num('left5')+'　右 '+num('right3')+' / '+num('right5')})}
 function load(){
 let d=data[sel.selectedIndex];panel.replaceChildren();document.querySelector('strong').textContent=d.decision
 d.clips.forEach((c,i)=>{let a=document.createElement('article');panel.append(a);a.innerHTML='<h2></h2><video controls muted preload="auto"></video><h3></h3><img alt="导出片文字区域"><p></p><small></small>'
 a.querySelector('h2').textContent=['原构图','居中放大','自动保护'][i];a.querySelector('video').src=c.url
 a.querySelector('h3').textContent=(c.pairs.map(p=>p.join(' → ')).join(' / ')||'未读齐')+(c.conflicts.length?' · 另有冲突':'')})
 let steps=document.querySelector('#steps');steps.replaceChildren()
 d.clips[0].rows.forEach((r,i)=>{let b=document.createElement('button');b.textContent=(r.frame/30).toFixed(1)+' 秒';b.onclick=()=>seek(i);steps.append(b)})
 seek(0)}
 data.forEach(d=>sel.add(new Option(d.start+' 秒起'+(d.seed?' · 模板片段':''))))
 sel.onchange=load;document.querySelector('#play').onclick=()=>videos().forEach(v=>{v.currentTime=0;v.play()})
 document.querySelector('#pause').onclick=()=>videos().forEach(v=>v.pause());load()</script></html>"""
    (root / "index.html").write_text(
        page.replace("DATAHERE", json.dumps(outputs, ensure_ascii=False).replace("<", r"\u003c")),
        encoding="utf8",
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
