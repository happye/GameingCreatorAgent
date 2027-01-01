"""Review only unmixed output frames within each pickup, using the existing OCR criteria."""

import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp


def module(name):
    return runpy.run_path(str(Path(__file__).with_name(name + ".py")))


r = module("check-shot-cut-evidence")
read, sha = r["verified"], r["sha"]
pairs = module("replay-shot-award-studio")["pairs"]
longest = module("retime-shot-award")["longest"]


def assess(rows, meta, sources):
    assert [x["frame"] for x in rows] == list(range(meta["frames"]))
    starts = meta["start"]
    length, overlap = meta["length"], meta["overlap"]
    assert starts == [i * (length - overlap) for i in range(len(sources))]
    assert starts[-1] + length == len(rows)
    events = []
    for i, (start, source) in enumerate(zip(starts, sources, strict=True)):
        lo = start + (overlap if i else 0)
        hi = start + length - (overlap if i + 1 < len(starts) else 0)
        part = [dict(x, index=x["frame"], us=round(x["frame"] * 1e6 / 30)) for x in rows[lo:hi]]
        names, numbers, conflicts = [], [], []
        expected = source["expected"]
        for x in part:
            if x["score"] < 0.9:
                continue
            if x["name"]:
                names.append(x["frame"])
            if x["left"] and x["right"]:
                (
                    numbers if expected.endswith(f"从{x['left']}变成{x['right']}") else conflicts
                ).append(x["frame"])
        matches = [
            (a, b) for a, b, before, h in pairs(part) if expected.endswith(f"从{before}变成{h}")
        ]
        run = longest(numbers)
        events.append(
            dict(
                lo=lo,
                hi=hi,
                expected=expected,
                names=names,
                numbers=numbers,
                conflicts=conflicts,
                matches=matches,
                nameRun=longest(names),
                numberRun=run,
                eligible=bool(matches) and not conflicts and run >= 18,
            )
        )
    return events


def collect(root, folder, plan):
    evidence = read(folder / "readback.json")
    assert evidence["locations"] == sha(folder.parent / "locations.json")
    assert (
        read(folder.parent / "locations.json")["source"]
        == plan["sources"][0]["clip"]["sourceSha256"]
    )
    variants = {}
    for key, digest in evidence["inputs"].items():
        meta = read(root / (key + ".json"))
        assert sha(root / key / "video.mp4") == digest == meta["sha"]
        events = assess([x for x in evidence["rows"] if x["video"] == key], meta, plan["sources"])
        variants[key] = dict(meta=meta, events=events)
        print(
            key,
            [
                (x["nameRun"], x["numberRun"], len(x["conflicts"]), bool(x["matches"]))
                for x in events
            ],
        )
    return variants


def main(root, *folders):
    plan = read(root / "plan.json")
    variants = {}
    for folder in folders:
        new = collect(root, folder, plan)
        assert not new.keys() & variants.keys()
        variants.update(new)
    if "normal" in variants:
        normal = read(root / "normal-inputs.json")
        assert normal["sources"] == plan["sources"] and normal["input"] == plan["input"]
    out = Path(mkdtemp(dir=root, prefix="review-"))
    r["lib"]["save"](
        out / "review.json",
        dict(
            schemaVersion=1,
            plan=sha(root / "plan.json"),
            readback=[sha(f / "readback.json") for f in folders],
            variants=variants,
        ),
    )
    (out / "index.html").write_text(
        HTML.replace("DATA", json.dumps(variants, ensure_ascii=False).replace("<", r"\u003c")),
        encoding="utf8",
    )
    print(out)


HTML = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>五次拾取 · 转场后还能看清吗</title>
<style>body{background:#101821;color:#edf5fc;font:16px/1.6 system-ui;max-width:1040px;margin:auto;padding:16px}button{background:#263748;border:0;color:inherit;padding:9px 14px;margin:3px;cursor:pointer;border-radius:6px}button.active{background:#116963}video{width:100%;max-height:50vh}#bar{display:flex;height:24px;background:#3c4953}i{flex:1;cursor:pointer}small{color:#adbfcc}span{display:inline-block;width:18em}</style>
<h2>五次拾取 · 转场后还能看清吗</h2><nav></nav><video controls muted></video><div id="bar"></div>
<small>蓝色为物品名，绿色为计数，红色为其他读数，斜线为转场。点色带看单帧。下方显示最长连续帧数，18 帧约 0.6 秒。无声试片仅供核对。</small>
<div id="rows"></div><script>
const data=DATA,v=document.querySelector('video'),bar=document.querySelector('#bar'),rows=document.querySelector('#rows');
function seek(i){v.pause();v.currentTime=(i+.5)/30}
function button(el,text,fn){let b=document.createElement('button');b.textContent=text;b.onclick=fn;el.append(b);return b}
for(const [key,d] of Object.entries(data)){
 const b=button(document.querySelector('nav'),({direct:'直切',fade:'淡化',wipe:'向左擦除',slow:'半速',normal:'原速两秒'})[key]+' · '+(d.meta.frames/30)+' 秒',()=>{
 document.querySelectorAll('nav button').forEach(t=>t.classList.toggle('active',t===b));v.src='../'+key+'/video.mp4';rows.replaceChildren();bar.replaceChildren();
 for(let i=0;i<d.meta.frames;i++){
 let e=d.events.find(t=>t.lo<=i&&i<t.hi),c=document.createElement('i');
 c.style.background=!e?'repeating-linear-gradient(45deg,#222 0 3px,#888 3px 6px)':e.conflicts.includes(i)?'#f66':e.numbers.includes(i)?'#5db':e.names.includes(i)?'#6af':'';
 c.title='第 '+(i+1)+' 帧';c.onclick=()=>seek(i);bar.append(c)}
 for(let [i,e] of d.events.entries()){
 let row=document.createElement('div'),title=document.createElement('span');title.textContent=(i+1)+' · '+e.expected;row.append(title);
 for(let [k,label,n] of [['names','物品名',e.nameRun],['numbers','计数',e.numberRun]]){
 let a=e[k],j=a.find(x=>Array.from({length:n},(_,z)=>x+z).every(y=>a.includes(y)));
 button(row,label+' '+n+' 帧',()=>seek(j)).disabled=!a.length}
 row.append(!e.matches.length?' 未按顺序读齐':e.conflicts.length?' 读数冲突':e.eligible?' 计数达到 18 帧':' 计数不足 18 帧');rows.append(row)}
 });}
document.querySelector('nav button').click()
</script></html>"""

if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
