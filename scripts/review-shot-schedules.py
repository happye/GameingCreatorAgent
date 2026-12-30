"""Browser comparison, including the previous repair clips as a separate stress check."""

import json
import runpy
import sys
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("score-shot-schedules.py")))
lib = s["lib"]
read = s["s"]["verified"]


def main(folder, stress):
    base = read(folder / "schedules-v3.json")
    clock = read(folder / "speed.json")
    assert clock["scope"] == base["scope"] == lib["sha"](folder / "scope.json")
    values = read(stress / "readback.json")
    assert read(stress / "scope.json")["readback"] == lib["sha"](stress / "readback.json")
    prior = []
    for key in ("draft", "merged"):
        for n in (16, 31):
            rows = [x for x in values["rows"] if x["video"] == key and x["line"] == n]
            expected = ("65", "66") if key == "merged" and n == 31 else ("64", "65")
            prior.append(
                dict(
                    video=key, line=n, results=s["compare"](rows, expected), hasPair=key == "merged"
                )
            )
    speed = {}
    for method in ("full", "tracking"):
        times = [r["elapsed"] for c in clock["reports"] for r in c["measurements"][method]]
        speed[method] = dict(frames=len(times), seconds=sum(times))
    data = dict(
        main=base["cases"],
        stress=prior,
        methods=s["METHODS"],
        speed=speed,
        changed=sum(len(r["changed"]) for r in clock["reports"]),
    )
    lib["save"](
        folder / "comparison.json",
        dict(
            schemaVersion=1,
            input=lib["sha"](folder / "schedules-v3.json"),
            stressSha=lib["sha"](stress / "readback.json"),
            **data,
        ),
    )
    page = """<!doctype html><meta charset=utf-8><title>抽帧复盘</title><style>
 body{max-width:1120px;margin:2em auto;background:#eef3f7;color:#19344c;font:16px/1.65 system-ui;padding:12px}section{background:white;margin:1em 0;padding:18px;border-radius:14px}select{font:inherit;padding:9px;border:1px solid #8299aa;border-radius:9px}table{border-collapse:collapse;text-align:center;width:100%}th,td{padding:7px;border-bottom:1px solid #e3ebf0}td:first-child,th:first-child{text-align:left}.yes{background:#c2ecde}.no{color:#965606}small{color:#465b74}section{overflow:auto}b{color:#00694f}</style>
 <h1>同样的识别次数，什么时候读字？</h1>
 <p>先从图标出现的帧里选，再读物品名与数量。每个窗口和采样起点使用相同的识别帧数。一次读齐要求先出现物品，再于 1.5 秒内读到正确的两端数字。</p>
 <select id="batch"><option value="main">同一录像的 12 个窗口</option><option value="stress">原剪点与修订版 4 个窗口</option></select>
 <select id="step"><option value="15">每秒 2 帧</option><option value="6">每秒 5 帧</option><option value="3">每秒 10 帧</option></select>
 <select id="metric"><option value="correct">读齐且无其他递增结果</option><option value="clean">读齐且无冲突数字</option><option value="anyCorrect">至少出现一次正确配对</option></select>
 <section id="total"></section><section id="detail"></section><p id="perf"></p>
 <small>时间窗来自已知事件位置。相同帧集合在多个起点重复出现，起点数不能当独立样本数。无完整提示的对照另列。整帧检索与局部追踪计时仅含定位，不含解码、OCR 和等待。</small>
 <script>const d=DATA,methods=Object.keys(d.methods),$=id=>document.getElementById(id);
 function render(){
 const metric=$('metric').value,rows=d[$('batch').value],step=+$('step').value;
 const trials=(x,m)=>x.results[step][m].phases,ok=p=>metric==='correct'?p.state==='correct':p[metric],count=(x,m)=>trials(x,m).filter(ok).length;
 let pos=rows.filter(x=>x.hasPair),neg=rows.filter(x=>!x.hasPair);
 $('total').innerHTML='<b>有物品和计数的窗口 '+pos.length+' 个 · 缺项对照 '+neg.length+' 个</b><table><tr><th>方法<th>读齐次数<th>读齐过的窗口<th>不同选帧组合<th>对照误报</tr>'+methods.map(m=>{
 let good=pos.flatMap(x=>trials(x,m)),bad=neg.flatMap(x=>trials(x,m));
 let distinct=pos.reduce((a,x)=>a+new Set(trials(x,m).map(p=>p.chosen.join(','))).size,0)
 return '<tr><td>'+d.methods[m]+'<td>'+good.filter(ok).length+'/'+good.length+'<td>'+pos.filter(x=>count(x,m)>0).length+'/'+pos.length+'<td>'+distinct+'<td>'+bad.filter(p=>p.state!=='miss').length+'/'+bad.length+'</tr>'}).join('')+'</table>';
 $('detail').innerHTML='<b>逐窗对照</b>　每格为 '+step+' 个起点中读齐的次数<table><tr><th>版本及句序'+methods.map(m=>'<th>'+d.methods[m]).join('')+'</tr>'+rows.map(x=>'<tr><td>'+({draft:'诊断',history:'历史',merged:'修订'})[x.video]+' '+x.line+(x.hasPair?'':' · 缺项')+methods.map(m=>{let n=count(x,m);return '<td class="'+(n===step?'yes':n?'':'no')+'">'+n}).join('')+'</tr>').join('')+'</table>';
 $('perf').textContent='定位 '+d.speed.full.frames+' 帧，全图扫描 '+d.speed.full.seconds.toFixed(2)+' 秒，局部追踪 '+d.speed.tracking.seconds.toFixed(2)+' 秒。位置或检出状态变化 '+d.changed+' 帧。'
 }document.querySelectorAll('select').forEach(x=>x.onchange=render);render();</script>"""
    (folder / "index.html").write_text(
        page.replace("DATA", json.dumps(data, ensure_ascii=False)), encoding="utf8"
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
