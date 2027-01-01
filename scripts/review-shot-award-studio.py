"""Audit rendered pickup evidence by actual decoded frame, not just the selected interval."""

import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("replay-shot-award-studio.py")))
read, sha = s["read"], s["sha"]


def audit(root, folder):
    meta = read(root / "cuts.json")
    study = read(root.parent / "study.json")
    assert meta["input"] == sha(root.parent / "study.json")
    data = read(folder / "readback.json")
    assert data["locations"] == sha(folder.parent / "locations.json")
    groups = {}
    for k, m in meta["cuts"].items():
        video = root / (k + ".mp4")
        assert sha(video) == m["sha"] == data["inputs"][k]
        (event,) = [
            r for r in study["source"]["view"]["timeline"] if r["eventId"] == k.rsplit("-", 1)[0]
        ]
        expected = event["observableFacts"][0]
        rows = [
            dict(x, us=round(x["frame"] * 1000000 / 30)) for x in data["rows"] if x["video"] == k
        ]
        assert [x["frame"] for x in rows] == list(range(m["frames"]))
        found = list(s["pairs"](rows))
        names = [x["frame"] for x in rows if x["name"]]
        numbers = [
            x["frame"]
            for x in rows
            if x["left"] and x["right"] and expected.endswith(f"从{x['left']}变成{x['right']}")
        ]
        matches = [
            (a, b) for a, b, left, right in found if expected.endswith(f"从{left}变成{right}")
        ]
        groups[k] = dict(
            name=k,
            expected=expected,
            n=m["frames"],
            clip=m["clip"],
            names=names,
            numbers=numbers,
            matches=matches,
        )
        print(k, len(names), len(numbers), matches)
    return groups


HTML = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>拾取镜头逐帧复看</title><style>
body{max-width:1120px;margin:3vw auto;padding:0 15px;background:#10171e;color:#e1eaef;font:16px/1.65 system-ui}
h1{font-size:26px;margin:0}p,small{color:#adbfce}button{font:inherit;padding:6px 11px;color:inherit;background:#263744;border:1px solid #435565;border-radius:7px;margin:4px;cursor:pointer}
button:hover,.chosen{background:#a1e5d0;color:#102829}button:disabled{opacity:.42;cursor:default}video{width:100%;aspect-ratio:16/9;background:#000;border-radius:10px}section{display:grid;grid-template-columns:3fr 1fr;gap:14px}#tabs button{width:98%;text-align:left}#tabs{max-height:510px;overflow-y:auto}
.row{display:flex;height:18px;margin:4px}i{flex:1;background:#2f4453;border-right:1px solid #17232e}i.name{background:#89d9cc}i.count{background:#ffbf69}i.at{outline:2px solid white;z-index:2}
@media(max-width:740px){section{grid-template-columns:1fr}}
</style><h1>物品名和计数都留在镜头里了吗？</h1>
<p>七条无声试片。上排绿色表示该帧读到“奇想星 ×1”，下排橙色表示读到目标计数。空格表示这次没读到，仍可暂停核对。</p>
<section><div><video muted playsinline controls></video>
<div class="row" id="names"></div><div class="row" id="numbers"></div>
<button id="name">看物品名</button><button id="count">看计数</button><button id="prev">上一帧</button><button id="next">下一帧</button> <span id="pos"></span>
<p id="desc"></p></div><aside id="tabs"></aside></section>
<small>每格一帧，30 帧为一秒。先有物品名，同一图标连续出现时在 1.5 秒内读到唯一、递增 1 的计数，才算配对。读到文字不保证正常观看速度下能看清。</small>
<script>
const data=DATA,$=id=>document.getElementById(id),v=document.querySelector('video');
let x=null;
function frame(){return Math.min(x.n-1,Math.floor(v.currentTime*30+.0001))}
function jump(i){v.pause();v.currentTime=(Math.max(0,Math.min(x.n-1,i))+.25)/30}
function show(r,b){x=r;v.pause();v.src='../'+x.name+'.mp4';document.querySelectorAll('.chosen').forEach(t=>t.classList.remove('chosen'));b.classList.add('chosen');
 for(const id of ['names','numbers']){const row=$(id);row.replaceChildren();for(let i=0;i<x.n;i++){const mark=document.createElement('i');mark.className=x[id].includes(i)?(id==='names'?'name':'count'):'';mark.onclick=()=>jump(i);row.append(mark)}}
 $('name').disabled=!x.names.length;$('count').disabled=!x.numbers.length;
 $('desc').textContent=x.expected+' · 名称 '+x.names.length+' 帧，计数 '+x.numbers.length+' 帧 · '+(x.matches.length?'已配对':'没有读齐')+' · 原片 '+(x.clip.startUs/1e6).toFixed(3)+' 秒起';
}
Object.values(data).sort((a,b)=>a.n-b.n||a.clip.startUs-b.clip.startUs).forEach((r,i)=>{const b=document.createElement('button');b.textContent=r.n/30+' 秒 · '+r.expected.split('从')[1].replace('变成',' → ')+' · '+(r.clip.startUs/1e6).toFixed(2)+' 秒起';b.onclick=()=>show(r,b);$('tabs').append(b);if(i===0)b.click()});
$('name').onclick=()=>jump(x.matches[0]?.[0]??x.names[0]);$('count').onclick=()=>jump(x.matches[0]?.[1]??x.numbers[0]);$('prev').onclick=()=>jump(frame()-1);$('next').onclick=()=>jump(frame()+1);
function tick(){const i=frame();$('pos').textContent='第 '+(i+1)+' / '+x.n+' 帧';for(const id of ['names','numbers']){const row=$(id);row.querySelector('.at')?.classList.remove('at');row.children[i]?.classList.add('at')}requestAnimationFrame(tick)}tick()
</script></html>"""


def main(root, folder):
    groups = audit(root, folder)
    out = Path(mkdtemp(dir=root, prefix="review-"))
    s["s"]["s"]["lib"]["save"](
        out / "summary.json",
        dict(
            schemaVersion=1,
            source=sha(root / "cuts.json"),
            output=sha(folder / "readback.json"),
            groups=groups,
        ),
    )
    html = HTML.replace("DATA", json.dumps(groups, ensure_ascii=False).replace("<", r"\u003c"))
    (out / "index.html").write_text(html, encoding="utf8")
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
