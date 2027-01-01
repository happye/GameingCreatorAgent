"""Inspect equal-budget schedules alongside the actual crops and raw disagreement."""

import json
import os
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("probe-shot-counter-split.py")))
read, sha = s["read"], s["sha"]


def data(out, root, plan, results):
    joint = read(root / "joint.json")
    assert sha(root / "joint.json") == plan["joint"] and joint["readback"] == sha(
        root.parent / "readback.json"
    )
    rows = read(root.parent / "readback.json")["rows"]
    wide = read(root / "wide.json")
    assert sha(root / "wide.json") == joint["inputs"]["wide"]
    paths = {}
    for x in wide["rows"]:
        p = root.parent / x["image"]
        assert sha(p) == x["parent"]
        paths[x["video"], x["line"], x["index"]] = Path(os.path.relpath(p, out)).as_posix()
    cases = []
    for c, item in zip(joint["results"]["single"], plan["cases"], strict=True):
        key = c["video"], c["line"]
        assert key == (item["video"], item["line"])
        frames = []
        for x in rows:
            if (x["video"], x["line"]) != key:
                continue
            i = x["index"]
            row = dict(x, name=i in c["names"])
            merged = s["s"]["decide"](row, {}, "phase")
            frames.append(
                dict(
                    i=i,
                    url=paths.get((*key, i)),
                    name=row["name"],
                    old=[x["left"], x["right"]],
                    pair=s["s"]["read_line"](x),
                    new=[merged["left"], merged["right"]],
                )
            )
        scores = {
            k: [x for x in v if (x["video"], x["line"]) == key] for k, v in results["phase"].items()
        }
        cases.append(dict(**item, frames=frames, scores=scores, target=c["target"]))
    return cases


def main(folder, stress):
    plan = read(folder / "plan.json")
    result = read(folder / "results.json")
    assert result["plan"] == sha(folder / "plan.json")
    out = Path(mkdtemp(dir=folder, prefix="review-"))
    cases = data(out, stress, plan["repair"], result["repair"]) + data(
        out, folder.parent, plan["regular"], result["regular"]
    )
    s["s"]["lib"]["save"](
        out / "review.json",
        dict(schemaVersion=1, results=sha(folder / "results.json"), cases=cases),
    )
    (out / "index.html").write_text(
        HTML.replace("DATA", json.dumps(cases, ensure_ascii=False).replace("<", r"\u003c")),
        encoding="utf-8",
    )
    print(out)


HTML = """<!doctype html><meta charset="utf-8"><title>同样次数，为什么挑不到字</title>
<style>body{background:#122132;color:#eff5fa;font:16px/1.55 system-ui;max-width:1080px;margin:16px auto}button,select{background:#294057;border:none;padding:7px 10px;color:inherit;border-radius:5px;cursor:pointer;margin:3px}img{width:100%}.pair{display:grid;grid-template-columns:1fr 1fr;gap:15px}#strip{display:flex;margin:12px 0}#strip button{padding:0;flex:1;height:38px;margin:1px;border-radius:1px}#strip .left{border-top:8px solid #62eed1}#strip .right{border-bottom:8px solid #ffbd69}#strip .focus{outline:2px solid white}button:disabled{opacity:.25}.pick{display:grid;grid-template-columns:1fr 1fr;text-align:left;align-items:center;gap:10px;width:99%}small{color:#b5c8da}h3{margin:5px}</style>
<h2>同样次数，为什么挑不到字</h2><select id="which"></select>起点<select id="offset"></select><small>蓝绿上沿为左列，橙色下沿为右列。点色带单独查看。</small>
<div id="strip"></div><div class="pair"><img id="large" alt="图标旁原始裁区"><div id="info"></div></div><div class="pair"><section><select id="a"></select><div id="left"></div></section><section><select id="b"></select><div id="right"></div></section></div>
<script>
const cases=DATA,$=id=>document.getElementById(id),methods={edge:'两端向内',split:'按画面分段',grid:'固定间隔',inside:'段内等分',halves:'等长两段',score:'分段取图标分数最高',change:'界面变化优先'};
const digits=x=>x?x.map(n=>n||'空').join(' → '):'未读齐';
cases.forEach((c,i)=>$('which').add(new Option((i<4?'修订组':'常规组')+' · '+({draft:'诊断',merged:'修订',history:'历史'})[c.video]+' 第 '+c.line+' 句 · '+(c.target?'有配对':'缺项'),i)));
for(let i=0;i<15;i++)$('offset').add(new Option(i,i));
for(let id of ['a','b'])for(const [k,v] of Object.entries(methods))$(id).add(new Option(v,k));
$('a').value='split';$('which').value=2;
function draw(){
 let c=cases[$('which').value],j=+$('offset').value,p=c.plans[j],a=$('a').value,b=$('b').value;
 function focus(f){$('large').src=f.url;$('info').textContent='窗内第 '+f.i+' 帧，编号从零开始。直接裁字'+(f.name?'读到物品名。':'未读到物品名。')+'分栏 '+digits(f.old)+'，整行 '+digits(f.pair)+'，合用 '+digits(f.new)+'。画面分段从第 '+c.split+' 帧进入后段。';[...$('strip').children].forEach((x,i)=>x.classList.toggle('focus',f.i===i))}
 $('strip').replaceChildren();
 for(let f of c.frames){let t=document.createElement('button');t.title='第 '+f.i+' 帧';t.disabled=!f.url;t.classList.toggle('left',p[a].includes(f.i));t.classList.toggle('right',p[b].includes(f.i));t.onclick=()=>focus(f);$('strip').append(t)}
 focus(c.frames[p[a][0]]||c.frames.find(f=>f.url));
 for(let [m,id] of [[a,'left'],[b,'right']]){
 let r=c.scores[m][j],side=$(id),h=document.createElement('h3');h.textContent=r.budget+' 帧 · '+(r.strict?'读齐且无冲突':r.state==='correct'?'读齐但有分歧':r.state==='miss'?'未配对':'配对冲突');side.replaceChildren(h);
 for(let i of p[m]){let f=c.frames[i],t=document.createElement('button'),im=document.createElement('img');im.src=f.url;t.className='pick';t.onclick=()=>focus(f);t.append(im,i+' · '+(f.name?'奇想星 ×1':digits(f.new))+(r.conflicts.includes(i)?' 分歧':''));side.append(t)}
 }}
document.querySelectorAll('select').forEach(x=>x.onchange=draw);draw()
</script>"""

if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
