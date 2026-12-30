"""Frame-linked comparison of actual encoded clips, OCR and source crops."""

import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

m = runpy.run_path(str(Path(__file__).with_name("export-shot-damage.py")))
s = m["s"]
PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>伤害数字导出复盘</title>
<style>body{background:#101827;color:#dce7f5;max-width:1440px;margin:auto;font:16px/1.5 system-ui;padding:1rem}button{font:inherit;padding:.45rem .9rem;border:0;border-radius:.4rem;background:#25364d;color:white;cursor:pointer}button:hover{background:#32557a}
#group{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,380px),1fr));gap:1rem}video{width:100%;background:black}article{background:#1c283e;border-radius:10px;padding:12px}b{color:#72eece}.wrong{color:#ffa382}
header{display:flex;gap:.75rem;flex-wrap:wrap;align-items:center}input{width:100%}p{color:#adbed4}img{max-width:100%}h2{font-size:18px}</style>
<h1>同一帧，三种导出</h1><p>两段无声试片，共 140 帧。拖动滑块逐帧比对，点击视频可单独播放。读数来自成片 OCR，横线表示未能确认。左上角放大窗显示同一时刻的原始画面。</p>
<header><button id="prev">上一帧</button><button id="next">下一帧</button><button id="error">下个误读</button><button id="gain">小窗多读出</button><button id="loss">小窗漏读</button><span id="stamp"></span></header>
<input aria-label="试片帧" type="range" id="slider" min="0" max="139" value="16">
<div id="group"></div><h2 id="truth"></h2><img id="pic" alt="原片累计伤害和连击栏"><p>目读值只用于开发校准。未核对的画面不判断正误。画面上出现累计值，不能据此认定这次攻击造成了同等伤害。</p>
<script>
const rows=DATA,el=id=>document.getElementById(id)
const labels=["普通缩放","小窗","大窗"]
el('group').innerHTML=labels.map((l,i)=>'<article><h2>'+l+'</h2><video muted controls preload="auto" src="../../damage-'+i+'.mp4"></video><div id="read'+i+'"></div></article>').join('')
const videos=[...document.querySelectorAll("video")]
function show(j){j=(j+rows.length)%rows.length;el("slider").value=j;let r=rows[j]
 el("stamp").textContent='试片第 '+(j+1)+' 帧 · 原片 #'+r.i+' · '+(r.us/1e6).toFixed(3)+' 秒'
 el("truth").textContent='原片目读 '+(r.target??'未核对')
 el("pic").src=r.img
 videos.forEach((v,k)=>{v.pause();v.currentTime=(j+.35)/30
 el("read"+k).innerHTML=r.val[k].map((x,i)=>(i?'放大窗':'原位置')+' <b class="'+(x&&r.target&&x!==r.target?'wrong':'')+'">'+(x??'—')+'</b>').join('　')})
}
function jump(test){let j=+el("slider").value;for(let n=1;n<=rows.length;n++){let k=(j+n)%rows.length;if(test(rows[k])){show(k);return}}}
el("prev").onclick=()=>show(+el("slider").value-1)
el("next").onclick=()=>show(+el("slider").value+1)
el("slider").oninput=e=>show(+e.target.value)
el("error").onclick=()=>jump(r=>r.target&&r.val.flat().some(x=>x&&x!==r.target))
el("gain").onclick=()=>jump(r=>r.target&&r.val[1][1]===r.target&&r.val[0][0]!==r.target)
el("loss").onclick=()=>jump(r=>r.target&&r.val[1][1]!==r.target&&r.val[0][0]===r.target)
Promise.all(videos.map(v=>v.readyState?Promise.resolve():new Promise(resolve=>v.addEventListener('loadedmetadata',resolve,{once:true})))).then(()=>show(+el("slider").value))
</script></html>"""


def run(root, reference):
    export = root.parent
    ref = s["read"](reference / "bind.json")
    fields = s["read"](reference.parent / "fields.json")
    assert ref["parent"] == s["sha"](reference.parent / "fields.json")
    data = [s["read"](export / f"scale-{j}.json") for j in range(3)]
    pairs = [s["read"](root / f"pair-{j}.json") for j in (1, 2)]
    for j, x in enumerate(data):
        assert x["sha"] == s["sha"](export / x["file"]) and x["reference"] == s["sha"](
            reference / "bind.json"
        )
        if j:
            assert pairs[j - 1]["parent"] == s["sha"](export / f"scale-{j}.json")
    labels = {i: v for g in ref["references"].values() for i, v in g.items()}
    out = Path(mkdtemp(dir=root, prefix="review-"))
    rows = []
    for i in map(str, m["IDS"]):
        x = fields["records"][i]
        path = (reference.parent if x["extra"] else reference.parents[1]) / f"{i}.png"
        assert s["sha"](path) == x["sha"]
        vals = [[data[0]["rows"][i]["value"]]] + [
            [p["rows"][i][k] for k in ("plain", "panel")] for p in pairs
        ]
        rows.append(
            dict(
                i=i,
                us=x["us"],
                val=vals,
                target=labels.get(i),
                img=path.resolve().relative_to(out, walk_up=True).as_posix(),
            )
        )
    (out / "index.html").write_text(
        PAGE.replace("rows=DATA", "rows=" + json.dumps(rows)), encoding="utf8"
    )
    print(out)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
