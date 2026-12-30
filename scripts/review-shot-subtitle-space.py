"""Browse matched subtitle placements at held-out frames without modifying the exports."""

import json
import runpy
import sys
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("mask-shot-subtitles.py")))
read, sha = s["read"], s["sha"]


def main(root):
    report = read(root / "retention.json")
    data = report["results"]
    for game, result in data.items():
        for key, digest in result["sources"].items():
            assert sha(root / f"{game}-{key}.json") == digest
        plan = read(root.parents[1] / (game + ".json"))
        result["plans"] = plan["plans"]
        result["summary"] = {}
        for k in result["sources"]:
            records = [r["readings"][k] for r in result["rows"]]
            result["summary"][k] = dict(
                known=sum(len(r["known"]) for r in result["rows"]),
                lost=sum(len(x["lost"]) for x in records),
                hit=sum(x["over"] >= 12 for x in records),
            )
    page = """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>字幕有没有挡住游戏里的字</title>
 <style>body{max-width:1400px;width:95%;margin:auto;background:#121b29;color:#ebf0f8;font:16px/1.6 system-ui}article{padding:10px;border-radius:8px;background:#1e2d40}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,490px),1fr));gap:12px}section{position:relative}img{width:100%;display:block}h3{margin:0}span{position:absolute;outline:1px solid #6affcf;pointer-events:none}span.bad{outline-color:#ff896d}a{color:#8ceed8}select,button{padding:8px;margin:5px;color:white;background:#273750;border:1px solid #6a7891}small{color:#cbd5e1}</style>
 <h1>字幕有没有挡住游戏里的字</h1>
 <p>每句用三个时间点选位置，另外两个时间点看结果。页面只展示没有参与选位的画面。原画和无字幕重编码版都在同一位置读出的字词才计数。绿框表示还能读到，橙框表示没能在原位再次读出。识别结果还需对照画面。</p>
 <select id="game"><option value="atom">代号 Atom</option><option value="town">心动小镇</option></select>
 <select id="filter"><option value="all">全部检查帧</option><option value="better">逐句避让后多读到字</option><option value="remain">逐句避让后仍有漏字</option><option value="risk">减少跳动后遮挡增加</option></select>
 <select id="frame"></select><button id="prev">上一帧</button><button id="next">下一帧</button>
 <label><input type="checkbox" id="boxes" checked>圈出原有文字</label>
 <main></main><p>重叠指字幕笔画和识别框相交至少 12 像素。位置变化次数按相邻两句统计。不同帧可能多次出现相同内容。这些画面用于检查排版，原诊断片的选镜问题仍然保留。</p>
 <script>
 const data=PAYLOAD,el=id=>document.getElementById(id),game=el('game'),frames=el('frame'),panel=document.querySelector('main')
 const names={control:'不加字幕',lane0:'默认位置',local:'逐句避让',stable:'减少位置跳动'}
 let rows
 function load(){
 rows=data[game.value].rows.filter(r=>{let x=r.readings;return ({all:true,better:x.local.lost.length<x.lane0.lost.length,remain:x.local.lost.length>0,risk:x.stable.over>x.local.over})[el('filter').value]})
 frames.replaceChildren();rows.forEach(r=>frames.add(new Option('第 '+r.line+' 句 · '+(r.frame/30).toFixed(2)+' 秒')))
 show()}
 function show(){
 panel.replaceChildren();if(!rows.length){panel.textContent='这款游戏没有符合条件的检查帧';return}
 let row=rows[frames.selectedIndex],g=data[game.value]
 for(const [key,title] of Object.entries(names)){
 let rec=row.readings[key],m=g.summary[key]
 let box=document.createElement('article');panel.append(box)
 box.innerHTML='<h3></h3><small></small><section><img></section><a>回看前后 1.5 秒</a>　<b></b>'
 box.querySelector('h3').textContent=title+' · 检查帧保留 '+(m.known-m.lost)+' / '+m.known+' 个字词'
 box.querySelector('small').textContent=key==='control'?'与字幕版相同的编码设置':'复查重叠 '+m.hit+' / '+g.rows.length+' 帧，字幕换位置 '+g.plans[key].changes+' 次'
 let im=box.querySelector('img');im.src=rec.image;im.alt=title
 box.querySelector('a').href='../'+game.value+'-'+key+'.mp4#t='+Math.max(0,row.frame/30-1.5)+','+(row.frame/30+1.5)
 box.querySelector('b').textContent=rec.lost.length?'原位未读出 '+rec.lost.map(i=>row.known[i].text).join(' '):row.known.length?'当前帧均保留':'没有可核对的字词'
 if(el('boxes').checked)row.known.forEach((w,i)=>{const p=document.createElement('span');if(rec.lost.includes(i))p.className='bad';Object.assign(p.style,{left:w.x/9.6+'%',top:w.y/5.4+'%',width:w.width/9.6+'%',height:w.height/5.4+'%'});im.parentNode.append(p)})
 }}
 game.onchange=load;el('filter').onchange=load;el('boxes').onchange=show;frames.onchange=show
 for(const k of ['prev','next'])el(k).onclick=()=>{if(rows.length){frames.selectedIndex=(frames.selectedIndex+rows.length+(k==='prev'?-1:1))%rows.length;show()}}
 el('filter').value='better';load()</script></html>"""
    (root / "index.html").write_text(
        page.replace("PAYLOAD", json.dumps(data, ensure_ascii=False).replace("<", r"\u003c")),
        encoding="utf8",
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
