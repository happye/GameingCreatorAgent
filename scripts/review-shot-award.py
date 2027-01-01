"""Local evidence review for four original narration lines. No model-written ground truth."""

import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("probe-shot-award.py")))
read, sha = s["read"], s["sha"]
HTML = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>复看口播里的“获得”</title>
<style>
body{margin:30px auto;padding:0 3vw;max-width:1240px;font:16px/1.65 system-ui;color:#24343a;background:#f4f6f4}
h1{font-size:26px}h2{font-size:19px}p{margin:10px 0}video{width:100%;background:#15262b;aspect-ratio:16/9;border-radius:12px}
main{display:grid;grid-template-columns:1.65fr 1fr;gap:20px}
select,button{font:inherit;color:inherit;cursor:pointer;background:white;border-radius:8px;padding:7px 12px;margin:3px;border:1px solid #c5d3d0;max-width:100%}
button:hover,.active{color:white;background:#20645b}article,aside{background:white;padding:18px;border-radius:16px}
#list{max-height:560px;overflow-y:auto}#list button{display:block;width:96%;text-align:left}small{color:#51666c}b{color:#176257}
summary{cursor:pointer}#facts{white-space:pre-wrap}#stage{color:#7a5010}
@media(max-width:760px){main{grid-template-columns:1fr}}
</style>
<h1>复看口播里的“获得”</h1>
<p>先看原片，再核对画面里发生的事。数字变大、捡到物品和装扮比拼得分，需要分别确认。</p>
<select id="key" aria-label="口播"></select><select id="filter" aria-label="筛选"><option value="all">全部候选</option><option value="unstable">换顺序后判断改变</option><option value="pass">旧筛选放行</option><option value="solo">逐条判断支持</option></select>
<span id="size"></span>
<p id="query"></p>
<main><article><b id="check"></b>
<video muted playsinline controls></video><div><button id="again" disabled>重播片段</button><button id="around" disabled>前后各多看两秒</button></div>
<small id="timing"></small><p id="stage" role="status"></p>
<details id="notes"><summary>查看识图记录和模型判断</summary><p id="facts"></p><p id="votes"></p><small>只比较同一模型对文字记录的判断。显示支持也需要回到原片核实。</small></details>
</article><aside><h2>原片候选</h2><div id="list"></div></aside></main>
<script>
const data=DATA,el=id=>document.getElementById(id),v=document.querySelector('video');
let current=null,end=0,token=0
for(const [key,r] of Object.entries(data)){const x=document.createElement('option');x.value=key;x.textContent=r.label;el('key').append(x)}
function jump(extra,play){
 const t=++token;v.pause();el('again').disabled=el('around').disabled=true;
 el('stage').textContent='正在定位…';
 const start=Math.max(0,current.event[1]/1e6-extra);end=current.event[2]/1e6+extra;
 v.onseeked=null;v.onerror=()=>el('stage').textContent='读取失败，请检查原片路径。';
 const seek=()=>{if(t!==token)return;end=Math.min(end,v.duration);v.onseeked=()=>{if(t!==token)return;v.onseeked=null;el('again').disabled=el('around').disabled=false;el('stage').textContent=extra?'正在看前后两秒':'已定位到候选区间';if(play)v.play().catch(()=>el('stage').textContent='点播放器继续播放。')};v.currentTime=start};
 if(v.getAttribute('src')!==current.url||v.readyState<1){v.onloadedmetadata=seek;v.src=current.url}else seek()
}
function show(x,btn){
 current=x;el('notes').open=false;
 document.querySelectorAll('.active').forEach(b=>b.classList.remove('active'));btn.classList.add('active');
 el('facts').textContent=x.obs;el('votes').textContent=['六条一批','同批倒序','单条输入'].map((label,i)=>label+' '+(x.model[i]?'支持':'证据不足')).join(' · ');
 el('timing').textContent=x.source+' · '+(x.event[1]/1e6).toFixed(3)+'～'+(x.event[2]/1e6).toFixed(3)+' 秒';
 jump(0,false)
}
function list(){
 const g=data[el('key').value],mode=el('filter').value;
 v.pause();token++;current=null;el('query').textContent=g.query;el('check').textContent='核对要求　'+g.claim;
 const rows=g.rows.filter(x=>({all:true,pass:x.hits.some(h=>h.clear),unstable:x.model[0]!==x.model[1],solo:x.model[2]})[mode]);
 el('list').replaceChildren();el('size').textContent=rows.length+' / '+g.rows.length+' 段';
 document.querySelector('article').hidden=!rows.length;
 if(!rows.length){el('list').textContent='没有符合筛选条件的片段。';return}
 rows.forEach((x,i)=>{const b=document.createElement('button');b.textContent=(x.event[1]/1e6).toFixed(2)+' 秒起　'+x.hits.map(h=>(h.mode==='hybrid'?'混合':'语义')+'第 '+h.rank+' 位').join(' / ');b.onclick=()=>show(x,b);el('list').append(b);if(!i)b.click()})
 el('list').scrollTop=0
}
el('again').onclick=()=>jump(0,true);el('around').onclick=()=>jump(2,true);el('filter').onchange=list;el('key').onchange=list;
function tick(){if(current&&!v.paused&&v.currentTime>=end){v.pause();el('stage').textContent='片段播放完毕'}requestAnimationFrame(tick)}list();tick()
</script></html>"""


def main(folder):
    root = folder.parent
    order = read(folder / "order.json")
    assert order["input"] == sha(root / "sentences.json")
    d = read(root / "sentences.json")
    path = root.parent / "drafts.json"
    assert d["draft"] == sha(path)
    plans = read(path)["games"]
    files = {}
    groups = {}
    for i, x in enumerate(d["rows"]):
        if "hits" not in x:
            continue
        game, index, claim = s["CLAIMS"][x["key"]]
        digest = x["event"][0]
        if digest not in files:
            (m,) = [v for v in plans[game]["sources"].values() if v["sha256"] == digest]
            p = Path(m["sourcePath"])
            assert sha(p) == digest and not m["originSeconds"]["numerator"]
            files[digest] = p
        p = files[digest]
        name = "暖暖" if game == "nikki" else "心动小镇"
        entry = groups.setdefault(
            x["key"],
            dict(label=f"{name}第 {index} 句 · {claim}", query=x["query"], claim=claim, rows=[]),
        )
        entry["rows"].append(
            dict(
                **x,
                source=p.name,
                url=p.as_uri(),
                model=[order["results"][k]["pred"][i] for k in ("first", "reverse", "alone")],
            )
        )
    out = Path(mkdtemp(dir=folder, prefix="review-"))
    html = HTML.replace("DATA", json.dumps(groups, ensure_ascii=False).replace("<", r"\u003c"))
    (out / "index.html").write_text(html, encoding="utf8")
    print(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
