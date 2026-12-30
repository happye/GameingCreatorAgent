"""Evaluate sensitivity to elapsed playback time. Keep long-interval repeats in totals."""

import json
import runpy
import sys
from pathlib import Path

tools = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read = tools["read"]
sha = tools["sha"]


def curve(plan):
    pairs = plan["pairs"]
    assert sum(p["end"] - p["start"] for p in pairs) == plan["totals"]["all"]
    # The average over every threshold in [0,T] is a linearly decreasing weighting.
    return dict(
        events=[
            [p["prev"], p["now"], p["lag"] / 30000000, (p["end"] - p["start"]) / 1000000]
            for p in pairs
        ],
        total=plan["totals"]["all"] / 1e6,
        count=[
            sum(p["end"] - p["start"] for p in pairs if p["lag"] <= t * 30000000) / 1e6
            for t in range(61)
        ],
        mean=[
            sum((p["end"] - p["start"]) * max(0, 1 - p["lag"] / (t * 30000000)) for p in pairs)
            / 1e6
            for t in (10, 20, 30, 60)
        ],
    )


def main(guard):
    original = guard.parents[1] / "repeat.json"
    handles = guard.parent / "handles.json"
    safe = guard / "drafts.json"
    ref = read(original)
    h = read(handles)
    g = read(safe)
    assert h["source"] == sha(original)
    data = {}
    for k, base in ref["rows"].items():
        if k == "nikki":
            continue
        a = h["results"][k]
        data[k] = [curve(x) for x in [base, a["15"], a["30"], g["results"].get(k, a["30"])]]

    def total(key):
        return [sum(data[k][i][key] for k in data) for i in range(4)]

    data["all"] = [
        dict(
            total=t,
            **{
                v: [sum(a) for a in zip(*(data[k][i][v] for k in data), strict=True)]
                for v in ("count", "mean")
            },
        )
        for i, t in enumerate(total("total"))
    ]
    for r in data["all"]:
        print(
            round(r["total"], 3),
            [round(r["count"][t], 3) for t in [18, 19, 20, 21, 22, 30]],
            list(map(lambda v: round(v, 3), r["mean"])),
        )
    tools["lib"]["save"](
        guard / "lag.json",
        dict(schemaVersion=1, sources=[sha(x) for x in (original, handles, safe)], data=data),
    )
    page = """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>重复量与播放间隔</title>
 <style>body{font:17px/1.7 system-ui;background:#101927;color:#e6ebf5;max-width:980px;margin:4% auto;padding:12px}svg{display:block;width:100%;background:#1d293b}input{width:70%}td,th{padding:6px;text-align:right;border-bottom:1px solid #41506a}table{width:100%}select{font:inherit}a{color:#79ded5}</style>
 <a href="index.html">回看收回的画面</a>
 <h1>同一段画面，隔多久又出现</h1><p>横轴为两次出现相隔的秒数，纵轴为这个范围内累计重播的秒数。拖动滑块查看不同范围。每次只比较同一原片时刻最近的两次出现，未区分有意回放。</p>
 <select id="game"><option value="all">三稿合计</option><option value="town">心动小镇</option><option value="atom">代号 Atom</option><option value="merged">无限暖暖</option></select>
 <input aria-label="播放间隔" id="lag" type="range" min="1" max="60" value="20"><b id="sec"></b>
 <svg viewBox="0 0 950 360"></svg>
 <table><thead><tr><th>方案</th><th>范围内重播</th><th>0 到 30 秒平均</th><th>整片重播</th></tr></thead><tbody></tbody></table>
 <p>平均值按每个时间范围等权计算。相隔越短，计入越多。这个指标只看重复间隔，不能判断观众是否觉得重复。半秒档只算计划。暖暖收回后沿用一秒档。</p>
 <h2>哪些句子重复得更多</h2><p>以下比较收回后与原诊断片，只列所选范围内增加超过一帧的句对。时长按最近一次出现归属。</p><ul id="more"></ul>\n <script>
 const data=DATAHERE, lag=document.querySelector('#lag'), game=document.querySelector('#game')
 const colors=['#ffc675','#82a8ff','#de99ff','#59dec1'], names=['原诊断','半秒档','一秒档','收回后']
 function show(){
 const more=document.querySelector('#more');more.replaceChildren()
 for(const k of game.value==='all'?['town','atom','merged']:[game.value]){
 const delta={}
 for(let i of [0,3])for(let [a,b,gap,seconds] of data[k][i].events)if(gap<=+lag.value){let key=a+' → '+b;delta[key]=(delta[key]||0)+(i?1:-1)*seconds}
 for(let [key,diff] of Object.entries(delta).sort((a,b)=>b[1]-a[1]))if(diff>1/30){let li=document.createElement('li');li.textContent=({town:'心动小镇',atom:'代号 Atom',merged:'无限暖暖'})[k]+' 第 '+key+' 句 · 多 '+diff.toFixed(2)+' 秒';more.append(li)}
 }
 if(!more.children.length)more.textContent='没有超过一帧的增加'
 const t=+lag.value, rows=data[game.value], ymax=Math.ceil(Math.max(...rows.map(r=>r.count[60]))/10)*10
 document.querySelector('#sec').textContent=t+' 秒'
 const x=i=>65+14*i,y=v=>315-280*v/ymax
 let svg=''
 for(let i=0;i<=60;i+=10)svg+='<text fill="white" x="'+x(i)+'" y="342">'+i+'</text>'
 for(let i=0;i<=4;i++){let val=ymax*i/4;svg+='<text fill="white" x="8" y="'+y(val)+'">'+val+'</text><path stroke="#445166" d="M65 '+y(val)+'H905"/>'}
 rows.forEach((r,i)=>{let path='M65 315';r.count.forEach((v,j)=>path+=' H'+x(j)+' V'+y(v));svg+='<path fill="none" stroke-width="2.7" stroke="'+colors[i]+'" d="'+path+'"/>'})
 document.querySelector('svg').innerHTML=svg+'<path stroke="white" d="M'+x(t)+' 22V315"/>'
 document.querySelector('tbody').innerHTML=rows.map((r,i)=>'<tr><th style="color:'+colors[i]+'">'+names[i]+'</th><td>'+r.count[t].toFixed(2)+'</td><td>'+r.mean[2].toFixed(2)+'</td><td>'+r.total.toFixed(2)+'</td></tr>').join('')
 }
 lag.oninput=show;game.onchange=show;show()</script></html>"""
    (guard / "lag.html").write_text(page.replace("DATAHERE", json.dumps(data)), encoding="utf8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
