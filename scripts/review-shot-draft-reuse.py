"""Local two-player review of time-aligned reused spans, with original narration."""

import json
import os
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import quote

p = runpy.run_path(str(Path(__file__).with_name("check-shot-draft-reuse.py")))
HTML = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>三稿重放核对</title>
<style>
*{box-sizing:border-box}body{background:#11181f;color:#edf2f4;font:16px/1.6 system-ui;margin:3vw auto;max-width:1200px;padding:0 16px}h1{font-size:26px;margin:0}small,p{color:#b9c8d5}article{background:#1c2834;padding:16px;border-radius:12px}video{width:100%;aspect-ratio:16/9;background:black;border-radius:6px}section{display:grid;grid-template-columns:1fr 1fr;gap:14px;margin:14px auto}button,select{background:#284055;color:inherit;font:inherit;padding:7px 12px;border-radius:8px;border:1px solid #42617b;margin:4px 3px;max-width:100%}button{cursor:pointer}button:hover,button.active{background:#a3e8cd;color:#122c2b}strong{color:#a3e8cd}#items{max-height:260px;overflow:auto}#items button{display:block;width:99%;text-align:left}#items button.active{font-weight:600}h3{font-size:16px;margin:4px auto}input{width:100%;accent-color:#a3e8cd}@media(max-width:700px){section{grid-template-columns:1fr}}
</style>
<h1>哪段画面又出现了？</h1>
<p>左右各放一次相同的原片区间。先听后一句，再切换口播，判断重放是否有用。只列连续重放至少一秒的片段。</p>
<select id="game" aria-label="游戏"><option value="town">心动小镇</option><option value="atom">代号 Atom</option><option value="nikki">暖暖</option></select>
<select id="arm" aria-label="剪辑版"><option value="revised">调整剪点后</option><option value="original">原诊断稿</option></select>
<select id="basis" aria-label="比较范围"><option value="direct">任意两句</option><option value="events">只和上一次比较</option></select>
<select id="mode" aria-label="筛选"><option value="all">最长重放优先</option><option value="adj">只看相邻两句</option><option value="near">十秒内再次出现</option><option value="diff">画面差异较大</option><option value="hint">已有整镜提示</option></select>
<strong id="count"></strong>
<section><article><h3 id="one"></h3><video muted playsinline></video><div id="before"></div></article><article><h3 id="two"></h3><video playsinline></video><div id="after"></div></article></section>
<input type="range" aria-label="共同进度" id="bar" min="0" step=".01" value="0"><div>
<button id="play">同时播放</button><button id="reset">回到片段开头</button><button id="sound">改听前一句</button><span id="info"></span></div>
<p id="status" role="status"></p><div id="items"></div>
<details><summary>怎么看这些数据</summary><p>“任意两句”显示两句之间的全部重合。多次出现会列出多对，时长不能相加。“只和上一次比较”将每个原片时刻对照最近一次出现。本版总重放按后一种算法计算，包含不足一秒的部分。两边是已有诊断片，保留原有剪辑和口播。播放时按成片时钟定位，浏览器可能相差几帧。画面差异较大指去掉两端各一帧、允许错开一帧后，96×54 灰度画面的逐帧平均绝对差第 95 百分位仍达到 6。这个筛选只帮助找出值得复看的片段。整镜提示来自原片三张缩略图。这里没有自动判定重放是否合理。</p></details>
<script>
const data=DATA,el=id=>document.getElementById(id),vs=[...document.querySelectorAll('video')],bar=el('bar');
let starts=[],duration=0,first=false,token=0,ready=false;
function pause(){vs.forEach(v=>v.pause());el('play').textContent='同时播放'}
function seek(s){pause();bar.value=s;vs.forEach((v,i)=>v.currentTime=starts[i]+s)}
function mute(){vs[0].muted=!first;vs[1].muted=first;el('sound').textContent=first?'改听后一句':'改听前一句'}
function controls(on){ready=on;for(const k of ['play','reset','sound','bar'])el(k).disabled=!on}
function choose(group,e,btn){
 const current=++token;pause();controls(false);document.querySelectorAll('.active').forEach(b=>b.classList.remove('active'));btn.classList.add('active');
 starts=[e.first/3e7,e.second/3e7];duration=(e.end-e.start)/1e6;bar.max=duration;bar.value=0;
 el('info').textContent='共用 '+duration.toFixed(2)+' 秒 · '+(e.hint?'整镜近似':'未提示近似');
 el('status').textContent='正在定位两处画面…';
 el('before').textContent=e.text[0];el('after').textContent=e.text[1];mute();
 let loaded=0;
 vs.forEach((v,i)=>{
 el(i?'two':'one').textContent='第 '+(i?e.now:e.prev)+' 句 · 成片 '+starts[i].toFixed(2)+' 秒';
 v.onseeked=null;v.onerror=()=>el('status').textContent='无法打开诊断片，请检查本机文件。';
 const set=()=>{if(current!==token)return;v.onseeked=()=>{if(current!==token)return;v.onseeked=null;if(++loaded===2){controls(true);el('status').textContent='两处已定位'}};v.currentTime=starts[i]};
 if(v.getAttribute('src')!==group.url||v.readyState<1){v.onloadedmetadata=set;v.src=group.url}else set()
 })
}
function list(){
 ++token;pause();controls(false);el('items').replaceChildren();const group=data[el('arm').value+'-'+el('game').value],mode=el('mode').value;
 const rows=group[el('basis').value].filter(e=>({all:true,adj:e.now===e.prev+1,near:e.lag<=3e8,diff:e.p95>=6,hint:e.hint})[mode]);
 el('count').textContent=rows.length+' 段 · 本稿总重放 '+(group.totals.all/1e6).toFixed(2)+' 秒';
 document.querySelector('section').hidden=!rows.length;document.querySelector('section').style.display=rows.length?'grid':'none';
 el('info').textContent='';el('status').textContent=rows.length?'':'本稿没有符合条件的片段。';bar.value=0;
 rows.forEach((e,i)=>{const b=document.createElement('button');b.textContent=((e.end-e.start)/1e6).toFixed(2)+' 秒　 第 '+e.prev+' → '+e.now+' 句　'+e.text[1];b.onclick=()=>choose(group,e,b);el('items').append(b);if(!i)b.click()});el('items').scrollTop=0
}
el('play').onclick=async()=>{if(!vs[0].paused)return pause();if(+bar.value>=duration-.03)seek(0);try{await Promise.all(vs.map(v=>v.play()));el('play').textContent='暂停'}catch{pause()}};
el('reset').onclick=()=>seek(0);bar.oninput=()=>seek(+bar.value);el('sound').onclick=()=>{first=!first;mute()};
function tick(){if(ready&&!vs[0].paused){const t=vs[0].currentTime-starts[0];bar.value=t;if(t>=duration-.015){pause();bar.value=duration}else if(!vs[1].seeking&&Math.abs(vs[1].currentTime-starts[1]-t)>.1)vs[1].currentTime=starts[1]+t}requestAnimationFrame(tick)}
vs.forEach(v=>v.onended=()=>{pause();bar.value=duration});document.querySelectorAll('select').forEach(s=>s.onchange=list);list();tick()
</script></html>"""


def main(root, retimed):
    out = Path(mkdtemp(dir=root, prefix="review-"))
    groups = {}
    for arm in ("original", "revised"):
        for game in ("atom", "nikki", "town"):
            name = arm + "-" + game
            path = root / (name + ".json")
            doc = p["read"](path)
            movie = p["folder"](root.parent, arm, game, retimed) / (game + ".mp4")
            assert (
                p["sha"](movie) == doc["video"]
                and p["sha"](root.parent / path.name) == doc["input"]
            )
            url = quote(Path(os.path.relpath(movie, out)).as_posix())
            doc["direct"].sort(key=lambda x: x["start"] - x["end"])
            doc["events"].sort(key=lambda x: x["start"] - x["end"])
            groups[name] = dict(**doc, url=url)
    html = HTML.replace("DATA", json.dumps(groups, ensure_ascii=False).replace("<", r"\u003c"))
    (out / "index.html").write_text(html, encoding="utf8")
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
