"""Inspect real exports against held-out word boxes. Keep apparent OCR errors visible."""

import json
import runpy
import sys
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read, sha = s["read"], s["sha"]


def main(root, burn):
    report = read(root / "results.json")
    peer = root.parent
    assert burn.parent == peer.parent
    items = []
    for game, group in report["results"].items():
        assert group["input"] == sha(root / (game + ".json"))
        selected = read(peer / (game + ".json"))
        assert selected["source"] == sha(peer.parent / (game + ".json"))
        plans = read(peer.parent / (game + ".json"))["plans"]
        plans["ties"] = selected["plan"]
        urls = []
        for key in ("lane0", "local", "stable", "ties"):
            if key == "ties":
                record = read(peer / (game + "-export.json"))
                path = Path(record["file"])
                assert record["source"] == sha(peer / (game + ".json")) and record["sha"] == sha(
                    path
                )
            else:
                path = burn / f"{game}-{key}.mp4"
                record = read(path.with_suffix(".json"))
                assert record["source"] == selected["source"] and record["video"] == sha(path)
            urls.append(path.resolve().as_uri())
        for row in group["rows"]:
            assert sha(root / row["file"]) == row["sha"]
            hits = [
                row["hits"][plans[k]["lanes"][row["line"] - 1]]
                for k in ("lane0", "local", "stable", "ties")
            ]
            items.append(
                dict(
                    game=game,
                    urls=urls,
                    hits=hits,
                    frame=row["frame"],
                    line=row["line"],
                    boxes=row["boxes"],
                    file=row["file"],
                )
            )
    items.sort(key=lambda r: (-r["hits"][3], -max(r["hits"])))
    page = """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>字幕避让 · 复查 204 帧</title>
 <style>body{max-width:1360px;margin:1% auto;width:94%;font:16px/1.6 system-ui;background:#0e1926;color:#eff4ff}button,select{padding:8px;background:#244466;color:white;margin:5px;border:1px solid #7996ad}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,510px),1fr));gap:10px}div{position:relative}video{width:100%;display:block}span{position:absolute;outline:1px solid #f7ac55}strong{color:#74dfc4}a{color:#81ece2}</style>
 <h1>减少字幕跳动后，还有哪里被挡住</h1>
 <p>每句新增 4 帧，共 204 帧。橙框来自没有字幕的原画，也会误圈人物或图标。画面暂停在检查时刻，点击标题可播放附近片段。</p>
 <select id="list"></select><button id="prev">上一处</button><button id="next">下一处</button><label><input type="checkbox" checked id="mark">显示识别框</label>
 <p id="hint"></p><main></main>
 <p>标题中的数字分别是这 204 帧里相交至少 12 像素的帧数、两稿累计换位次数。下方每帧统计的是字幕覆盖识别框的像素数。四种排版共用同一批原画和音轨，均为实验版本。</p>
 <script>
 const data=PAYLOAD,el=id=>document.getElementById(id),list=el('list'),names=['默认位置','逐句避让','减少跳动','仅在相同遮挡时调位']
 const panels=names.map((n,j)=>{let a=document.createElement('article');a.innerHTML='<a></a>　<strong></strong><div><video muted preload="auto"></video></div>';document.querySelector('main').append(a);a.querySelector('a').textContent=n+' · '+data.filter(x=>x.hits[j]>=12).length+' 帧 / '+MOVES[j]+' 次';return a})
 function show(){
 const item=data[list.selectedIndex],t=item.frame/30
 el('hint').textContent=({'atom618':'原图中人物和光效被读作“00”，这里需看角色有无遮挡。','town3837':'右下角按钮被读作“060k”。同时检查咖啡机的名称。','town5318':'三档位置均碰到识别框，请对照原有宣传文字。'})[item.game+item.frame]||'检查游戏文字和主体。'
 panels.forEach((a,i)=>{let v=a.querySelector('video'),div=a.querySelector('div')
 if(v.src!==item.urls[i])v.src=item.urls[i]
 v.currentTime=t+.005
 a.querySelector('a').href=item.urls[i]+'#t='+Math.max(0,t-1.5)+','+(t+1.5)
 a.querySelector('strong').textContent=item.hits[i]+' 像素'
 div.querySelectorAll('span').forEach(x=>x.remove())
 if(el('mark').checked)item.boxes.forEach(([x,y,r,b])=>{let tag=document.createElement('span');Object.assign(tag.style,{left:x/9.6+'%',top:y/5.4+'%',width:(r-x)/9.6+'%',height:(b-y)/5.4+'%'});div.append(tag)})
 })}
 data.forEach(r=>list.add(new Option((r.game==='atom'?'代号 Atom':'心动小镇')+' · 第 '+r.line+' 句 · '+(r.frame/30).toFixed(2)+' 秒')))
 list.onchange=show;el('mark').onchange=show
 for(const k of ['prev','next'])el(k).onclick=()=>{list.selectedIndex=(list.selectedIndex+data.length+(k==='prev'?-1:1))%data.length;show()}
 show()</script></html>"""
    moves = [
        sum(v["stats"][k]["changes"] for v in report["results"].values())
        for k in ("lane0", "local", "stable", "ties")
    ]
    (root / "index.html").write_text(
        page.replace("MOVES", json.dumps(moves)).replace("PAYLOAD", json.dumps(items)),
        encoding="utf8",
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
