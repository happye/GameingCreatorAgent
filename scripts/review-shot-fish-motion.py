"""T01 local review. Compare source-frame mapping and OCR at the same spoken word."""

import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

w = runpy.run_path(str(Path(__file__).with_name("retime-shot-fish.py")))
s = w["s"]
LABELS = {
    "middle": "按事件中点",
    "align": "对齐词音",
    "protect": "保留动作起点",
    "tail": "只放慢后段",
    "warp": "按时间分段",
    "fixed18": "按帧分段 · 常规画质",
    "fixed12": "按帧分段 · 高画质",
}
PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>收竿和奖励逐帧对照</title>
<style>body{font:16px/1.5 system-ui;max-width:1020px;margin:auto;padding:18px;color:#162943;background:#f3f6f9}h1{font-size:24px;margin:0}video{width:100%;max-height:52vh;background:#142035}button{font:inherit;background:#fff;color:inherit;padding:6px 12px;border:1px solid #d0d7e0;border-radius:6px;cursor:pointer}button[aria-pressed=true]{background:#183e58;color:white}table{border-collapse:collapse;width:100%;font-variant-numeric:tabular-nums}td,th{text-align:center;padding:4px;border-bottom:1px solid #d9dfe7}nav{margin:8px 0}td:first-child{text-align:left}small{color:#465771}</style>
<h1>“鲈鱼”说出口时，奖励出现了吗？</h1><p>点击版本名保留当前播放位置。表中偏差相对指定奖励帧，正数表示画面晚于词音。读数统计从“鲈鱼”到“手感”前的 27 帧。</p>
<video controls playsinline></video><nav><button id="term">跳到“鲈鱼”</button> <button id="reel">看收竿</button> <button id="reward">看奖励结束</button> <span id="now"></span></nav>
<table><thead><tr><th>版本</th><th>偏差（毫秒）</th><th>进入下个镜头（帧）</th><th>四倍读全（帧）</th><th>多尺寸读全（帧）</th><th>最长连续（帧）</th></tr></thead><tbody></tbody></table><p><small>读全指识别出“海鲈鱼+1”。多尺寸包括两倍、三倍和四倍，任一路读全即计入。未测的写作横线。OCR 漏读不表示观众看不清。</small></p>
<script>
const data=ITEMS,v=document.querySelector('video')
let offset=0,playing=false
function go(i){
 if(v.readyState>=1){offset=v.currentTime;playing=!v.paused}
 document.querySelectorAll('tbody button').forEach((b,j)=>b.setAttribute('aria-pressed',i===j))
 v.onloadedmetadata=()=>{v.currentTime=offset;if(playing)v.play().catch(()=>{})}
 v.src=data[i].url
}
data.forEach((d,i)=>{
 const row=document.createElement('tr')
 row.innerHTML='<td><button>'+d.label+'</button></td>'+[d.delta,d.cross,d.four,d.combined??'—',d.streak??'—'].map(n=>'<td>'+n+'</td>').join('')
 row.querySelector('button').onclick=()=>go(i)
 document.querySelector('tbody').append(row)
})
for (const [id,n] of [['term',53],['reel',30],['reward',96]])document.getElementById(id).onclick=()=>{v.pause();v.currentTime=(n+.1)/30}
v.ontimeupdate=()=>document.getElementById('now').textContent='第 '+Math.min(157,Math.floor(v.currentTime*30))+' 帧（从 0 计）'
go(5)</script></html>"""


def review(first, second):
    base = first.parent.parent
    assert second.parent.parent == base
    out = Path(mkdtemp(dir=base, prefix="fish-review-"))
    items = []
    sources = {}
    for folder in (first, second):
        trace = s["read"](folder / "trace.json")
        sources[folder.name] = s["sha"](folder / "trace.json")
        assert trace["parent"] == s["sha"](folder.parent / "sync.json")
        for name, row in trace["rows"].items():
            root = folder.parent if (folder.parent / name).exists() else base
            clip = root / name
            assert s["sha"](clip) == row["sha"]
            label = LABELS[clip.stem.split("-")[1]]
            item = dict(
                label=label,
                url=clip.resolve().relative_to(out.resolve(), walk_up=True).as_posix(),
                delta=row["deltaMs"],
                four=len(row["exact"]),
                cross=row["crossCut"],
                bytes=clip.stat().st_size,
                sha=row["sha"],
            )
            found = set()
            evidence = {}
            for f in ("readability-2.json", "readability.json", "readability-4.json"):
                if not (root / f).exists():
                    continue
                entry = w["checked"](root / f)["results"][name]
                assert entry["sha"] == row["sha"]
                found.update(entry["fullFrames"])
                evidence[f] = s["sha"](root / f)
            if len(evidence) == 3:
                hits = sorted(found.intersection(row["window"]))
                item.update(
                    combined=len(hits),
                    streak=w["ocr"]["longest"](hits),
                    hits=hits,
                    evidence=evidence,
                )
            print(label, item["four"], item.get("combined"), item.get("streak"))
            items.append(item)
    items.sort(key=lambda x: list(LABELS.values()).index(x["label"]))
    assert [i["label"] for i in items] == list(LABELS.values())
    s["s"]["lib"]["save"](out / "review.json", dict(schemaVersion=1, sources=sources, items=items))
    (out / "index.html").write_text(
        PAGE.replace("ITEMS", json.dumps(items, ensure_ascii=False)), encoding="utf8"
    )
    print(out)


if __name__ == "__main__":
    review(*map(Path, sys.argv[1:]))
