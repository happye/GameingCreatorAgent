"""Review matched changes around clip boundaries using the actual diagnostic exports."""

import json
import runpy
import sys
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read = s["read"]
sha = s["sha"]


def main(root, merged):
    p = read(root / "pixels.json")
    d = read(root / "drafts.json")
    assert p["source"] == sha(root / "drafts.json")
    prior = read(root.parents[1] / "repeat.json")
    handles = read(root.parent / "handles.json")
    assert handles["source"] == sha(root.parents[1] / "repeat.json") and d["handles"] == sha(
        root.parent / "handles.json"
    )
    labels = dict(nikki="无限暖暖", town="心动小镇", atom="代号 Atom")
    payload = {}
    for game, r in p["results"].items():
        name = "merged" if game == "nikki" else game
        x = (merged if game == "nikki" else root.parents[2]) / (game + ".mp4")
        y = root / (game + ".mp4")
        assert sha(x) == r["old"] and sha(y) == r["new"]
        payload[game] = dict(
            name=labels[game],
            urls=[x.resolve().as_uri(), y.resolve().as_uri()],
            checks=sorted(r["checks"], key=lambda a: -a["peak"]),
            texts=[x["text"] for x in d["games"][game]["lines"]],
            before=prior["rows"][name],
            after=handles["results"][name]["30"],
        )
    html = """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>剪点移动前后</title>
 <style>body{max-width:1160px;margin:auto;background:#111827;color:#e5e7eb;font:16px/1.6 system-ui;padding:20px}div{display:flex;gap:12px;flex-wrap:wrap}article{flex:1;min-width:300px}video{width:100%;background:#000}button,select{max-width:100%;margin:4px;padding:8px;background:#243449;color:white;border:1px solid #637287}strong{color:#66e8ce}small{color:#bfcee2}</style>
 <h1>移动剪点以后，哪里还在重播</h1>
 <p>两边是同一句口播，右侧只改取景起点。暖暖两边都沿用已修订的拾取片段。右侧静音，画面可逐帧查看。蓝色空镜表示仍缺素材。</p>
 <select id="game" aria-label="游戏"></select><strong id="stats"></strong>
 <div><article>原诊断片<video controls preload="metadata"></video></article><article>移动剪点后<video controls muted preload="metadata"></video></article></div>
 <button id="back">上一帧</button><button id="play">一起播放</button><button id="stop">暂停</button><button id="ahead">下一帧</button>
 <h2>检查新带入的画面</h2><small>按新增部分相邻帧的最大亮度变化排序。闪光和镜头移动也可能排在前面。</small>
 <p><select id="cut" aria-label="移动的剪点"></select><button id="edge">查看变化最大处</button><button id="begin">定位句首</button></p><p id="quote"></p>
 <h2>核对重复片段</h2><select id="side"><option value="after">移动后</option><option value="before">移动前</option></select><select id="pair"></select>
 <button id="first">上一次出现</button><button id="second">再次出现</button><p id="repeat"></p>
 <script>
 const data=DATAHERE, el=id=>document.getElementById(id), players=[...document.querySelectorAll('video')], game=el('game'), cut=el('cut'), pair=el('pair')
 let info, pairs
 function stop(){players.forEach(v=>v.pause())}
 function seek(t){stop();players.forEach(v=>v.currentTime=Math.max(0,t))}
 function sync(){const row=info.checks[cut.selectedIndex];el('quote').textContent=info.texts[row.line-1];seek(row.jump/30)}
 function loadPairs(){pairs=info[el('side').value].pairs.slice().sort((a,b)=>a.lag-b.lag);pair.replaceChildren()
 pairs.forEach(r=>pair.add(new Option('第 '+r.prev+' → '+r.now+' 句 · 相隔 '+(r.lag/3e7).toFixed(2)+' 秒 · 重复 '+((r.end-r.start)/1e6).toFixed(2)+' 秒')));describe()}
 function describe(){const p=pairs[pair.selectedIndex];el('repeat').textContent=info.texts[p.prev-1]+' → '+info.texts[p.now-1]}
 function load(){stop();info=data[game.value];players.forEach((v,i)=>v.src=info.urls[i])
 el('stats').textContent=['20','all'].map(k=>(k==='all'?'整片':'20 秒内')+'重复 '+[info.before,info.after].map(x=>(x.totals[k]/1e6).toFixed(2)).join(' → ')+' 秒').join('　')
 cut.replaceChildren();info.checks.forEach(x=>cut.add(new Option('第 '+x.line+' 句 · '+(x.shift>0?'推迟':'提前')+Math.abs(x.shift)+' 帧')))
 loadPairs();sync()}
 for(const [key,r] of Object.entries(data))game.add(new Option(r.name,key))
 game.onchange=load;cut.onchange=sync;pair.onchange=describe;el('side').onchange=loadPairs
 el('edge').onclick=sync;el('begin').onclick=()=>seek(info.checks[cut.selectedIndex].start/30)
 for(const key of ['first','second'])el(key).onclick=()=>seek(pairs[pair.selectedIndex][key]/3e7)
 el('back').onclick=()=>seek((Math.round(players[0].currentTime*30)-1)/30)
 el('ahead').onclick=()=>seek((Math.round(players[0].currentTime*30)+1)/30)
 el('stop').onclick=stop;el('play').onclick=()=>{players[1].currentTime=players[0].currentTime;players.forEach(v=>v.play())}
 load()</script></html>"""
    (root / "index.html").write_text(
        html.replace("DATAHERE", json.dumps(payload, ensure_ascii=False).replace("<", r"\u003c")),
        encoding="utf8",
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
