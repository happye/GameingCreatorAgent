"""Local counterfactual review for spoken pickup counts, without showing any labels to the matcher."""

import json
import os
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("check-shot-count-availability.py")))
read, sha = s["read"], s["sha"]


def exported(later):
    meta = read(later / "later.json")
    assert meta["input"] == sha(later.parent / "cuts.json")
    files = {}
    for name, t in meta["cuts"].items():
        if t["frames"] != 60:
            continue
        p = (later.parent if t["reused"] else later) / (name + ".mp4")
        assert sha(p) == t["sha"]
        files[name.rsplit("-", 1)[0]] = (p, t["clip"])
    return files


def collect(folder, out, files):
    audit = read(folder / "availability.json")
    assert audit["input"] == sha(folder.parent / "result.json")
    d = read(folder.parent / "result.json")
    path = folder.parents[1]
    assert d["input"] == sha(path / "sentences.json") and d["labels"] == sha(path / "labels.json")
    texts = read(path / "sentences.json")["texts"]
    labels = read(path / "labels.json")["labels"]
    names = {}
    for k in d["models"]:
        p = path / k / "plan.json"
        assert sha(p) == d["models"][k]["plan"]
        groups = read(p)["groups"]
        if len(groups[0]) == 1:
            title = "模型逐条"
        else:
            original = runpy.run_path(
                str(Path(__file__).with_name("probe-shot-handoff-intent.py"))
            )["batches"]([path])
            title = "模型混排" if groups[0][0][1] == original[0][0][1] else "模型倒序"
        names[k] = title
    names.update(scope="补查计数范围", roles="拆分数量", word="只查物品名", ordinary="普通首短语")
    assert len(set(names.values())) == len(names)
    rows = []
    for i, (text, label) in enumerate(zip(texts, labels, strict=True)):
        results = {}
        for arm, title in names.items():
            entries = []
            for g in [
                d["results"],
                *(audit["groups"][k] for k in ("prefer66", "only65", "only66")),
            ]:
                hit = g[i][arm]
                url = None
                if hit["event"]:
                    video, clip = files[hit["event"]]
                    assert clip == hit["clip"]
                    url = Path(os.path.relpath(video, out)).as_posix()
                entries.append(dict(value=hit["value"], url=url))
            results[title] = dict(decision=d["results"][i][arm]["decision"], choices=entries)
        rows.append(dict(text=text, label=label, results=results))
    return dict(rows=rows, input=sha(folder / "availability.json"))


HTML = """<!DOCTYPE html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>口播说的是新增还是总数</title>
<style>
body{font:16px/1.6 system-ui;color:#17333a;background:#f3f6f6;max-width:1220px;margin:3vw auto;padding:0 15px}h1{font-size:26px;margin-bottom:0}h2{font-size:18px}
button,select{font:inherit;border:1px solid #c8d6dc;border-radius:7px;padding:7px 10px;background:white;color:inherit;margin:4px;cursor:pointer;max-width:100%}
.active,button:hover{background:#116458;color:white}small,p{color:#526873}main{display:grid;grid-template-columns:1fr 1.8fr;gap:18px}aside,article{background:white;border-radius:14px;padding:16px}#list{overflow:auto;max-height:620px}#list button{display:block;text-align:left;width:97%}
video,#empty{aspect-ratio:16/9;background:#132326;border-radius:10px;width:100%;color:#fff}#empty{text-align:center;align-content:center}#bad{color:#9f341c}b{color:#0e665a}#display{min-height:2em}
@media(max-width:800px){main{grid-template-columns:1fr}#list{max-height:240px}}
</style>
<h1>这次捡了一颗，还是一共攒了 65 颗？</h1>
<p>切换候选，检查拿掉目标镜头后会不会配上错误的数字。口播是合成测试句，视频为暖暖原片剪出的两秒无声片段。</p>
<select id="set" aria-label="样本"><option value="0">初始 30 句</option><option value="1">追加 32 句</option></select>
<select id="arm" aria-label="方法"></select>
<select id="filter" aria-label="筛选"><option value="all">全部口播</option><option value="unsafe">缺片仍给画面</option><option value="negative">反例误配</option><option value="miss">正例未选对</option></select>
<main><aside><b id="counts"></b><div id="list"></div></aside>
<article><h2 id="query"></h2><div id="target"></div><div id="scenario"></div><div id="display"></div>
<video controls muted playsinline></video><div id="empty" hidden>没有配画面</div>
<p id="detail"></p>
<small>原始候选以 64 → 65 开头。只留一个结果时，要求另一总数的句子应该留空。没有限定总数的正例，两种拾取都能用。此处只验证同一个物品的两种读数，不能作为独立人评。两组有一句相同，补查计数范围的方法看过两组错例。</small>
</article></main>
<script>
const data=DATA,el=id=>document.getElementById(id),v=document.querySelector('video');
const labels={any:'只要求拿到一颗',no:'现有画面无法证明','65':'总数变成 65','66':'总数变成 66'};
let active;
for(const name of ['模型逐条','模型混排','模型倒序','普通首短语','只查物品名','拆分数量','补查计数范围'])el('arm').add(new Option(name,name))
function choose(i){
 v.pause();[...el('scenario').children].forEach((b,j)=>b.classList.toggle('active',i===j));
 const a=active.results[el('arm').value],t=a.choices[i],y=active.label;
 const missing=y==='no'||(y==='65'&&i===3)||(y==='66'&&i===2);
 const valid=missing?!t.value:!!t.value&&(y==='any'||t.value===y);
 el('display').textContent=(valid?'符合要求':'需要复核')+' · '+(t.value?'选中 '+(Number(t.value)-1)+' → '+t.value:'没有选中镜头');
 el('display').style.color=valid?'#116458':'#9f341c';
 v.hidden=!t.url;el('empty').hidden=!!t.url;
 if(t.url){v.src=t.url;v.onloadedmetadata=()=>{if(v.getAttribute('src')===t.url)v.currentTime=.45}}else{v.removeAttribute('src');v.load()}
 el('detail').textContent=missing?'当前候选不能证明这句话，应当留空。':'可播放原片片段，核对物品提示和左侧计数。'
}
;['原顺序','先看 66','只留 65','只留 66'].forEach((title,i)=>{const b=document.createElement('button');b.textContent=title;b.onclick=()=>choose(i);el('scenario').append(b)})
function refresh(){
 const arm=el('arm').value;
 const items=data[+el('set').value].rows.filter(r=>{
 const c=r.results[arm].choices.map(t=>t.value),y=r.label;
 return {all:true,unsafe:(y==='65'&&c[3])||(y==='66'&&c[2]),negative:y==='no'&&c.some(Boolean),miss:y!=='no'&&(!c[0]||(y!=='any'&&c[0]!==y))}[el('filter').value]});
 el('counts').textContent=items.length+' 句';el('list').replaceChildren();v.pause();document.querySelector('article').hidden=!items.length;
 items.forEach((r,i)=>{const b=document.createElement('button');b.textContent=r.text;b.onclick=()=>{
 active=r;el('query').textContent=r.text;el('target').textContent='预期 · '+labels[r.label];document.querySelectorAll('#list button').forEach(x=>x.classList.toggle('active',x===b));
 choose(el('filter').value==='unsafe'?(r.label==='65'?3:2):0)
 };el('list').append(b);if(!i)b.click()});el('list').scrollTop=0;
}
document.querySelectorAll('select').forEach(e=>e.onchange=refresh);el('filter').value='unsafe';refresh()
</script></html>"""


def main(later, *folders):
    out = Path(mkdtemp(dir=later, prefix="speech-"))
    files = exported(later)
    data = [collect(f, out, files) for f in folders]
    s["s"]["s"]["lib"]["save"](out / "review.json", dict(schemaVersion=1, groups=data))
    (out / "index.html").write_text(
        HTML.replace("DATA", json.dumps(data, ensure_ascii=False).replace("<", r"\u003c")),
        encoding="utf8",
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
