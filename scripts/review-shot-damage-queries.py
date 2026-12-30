"""S01 read-only local review of controlled queries with frame evidence."""

import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

m = runpy.run_path(str(Path(__file__).with_name("retrieve-shot-damage.py")))
s = m["s"]

PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>数字选镜复盘</title>
<style>body{font:16px/1.6 system-ui;background:#101827;color:#e0ebf9;max-width:1200px;margin:28px auto;padding:0 2vw}
small, p{color:#b4c6d9}select,button{padding:.55rem;font:inherit;color:inherit;background:#20324a;border:1px solid #37516b;border-radius:8px}button{cursor:pointer}
#cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px}article{background:#1c2a3e;padding:14px;border-radius:12px}img{width:100%;display:block;margin:10px 0}b{color:#73e0c0}
h2{margin:22px 0 12px} .warn{color:#ffb997} #ranks{display:flex;gap:6px;flex-wrap:wrap}</style>
<h1>数字选镜复盘</h1><p>同一批录像、78 个时刻。每个查询都是对照题。原检索只负责找候选，画面能否证明这句话还需要核实。</p>
<label>问题 <select id="form"></select></label> <label>参考值 <select id="val"></select></label> <button id="next">下一题</button>
<h2 id="q"></h2><p id="note"></p><div id="cards"></div>
<h2>原检索前十</h2><div id="ranks"></div><div id="peek"></div>
<script>
const {rows,info}=DATA,el=id=>document.getElementById(id)
const forms={grouped:"总伤害与千分位",exact:"累计伤害",alias:"总伤害",sameComma:"半角逗号",fullwidth:"全角逗号",english:"DAMAGE",combo:"连击",critical:"单次暴击",denial:"否定",bound:"超过阈值"}
for(const [k,v] of Object.entries(forms))el("form").add(new Option(v,k))
const values=rows.filter(r=>r.kind==="exact").map(r=>r.value)
for(const v of values)el("val").add(new Option(v,v))
el("val").value="4914"
function card(label,i,r){
 if(!i)return '<article>'+label+'<p>没有可用候选</p></article>'
 let x=info[i],ok=r.want===x.value
 return '<article>'+label+'<img src="../../roi-'+i+'.png"><b class="'+(ok?'':'warn')+'">'+x.value+'</b>　'+x.time+' 秒　#'+i+'</article>'
}
function update(){
 let r=rows.find(r=>r.kind===el("form").value&&r.value==el("val").value)
 el("q").textContent=r.q
 el("note").textContent=r.want?'可用累计值见原图。数字格式统一后仍需核对字段和数值。':["combo","critical","denial","bound"].includes(r.kind)?'这个问题不能直接用同值的累计伤害作答。仅展示检索候选。':'原片有这个参考值，当前 OCR 候选中缺少可用读数。'
 el("cards").innerHTML=card('原检索首选',r.top[0],r)+card('统一数字格式后',r.clean[0],r)+card('按字段和值查找',r.index[0],r)
 el("ranks").replaceChildren()
 el("peek").replaceChildren()
 for(const i of r.top){let b=document.createElement("button");b.textContent=info[i].value+" · #"+i;b.onclick=()=>{el("peek").innerHTML=card("所选原始裁区",i,r)};el("ranks").append(b)}
}
el("form").onchange=el("val").onchange=update
el("next").onclick=()=>{el("val").selectedIndex=(el("val").selectedIndex+1)%values.length;update()}
update()
</script></html>"""


def run(root):
    q = s["read"](root / "queries.json")
    assert q["parent"] == s["sha"](root.parent / "numbers.json")
    n = s["read"](root.parent / "numbers.json")
    assert n["parent"] == s["sha"](root.parents[1] / "search.json")
    loc = s["read"](root.parents[1] / "search.json")["records"]
    info = {}
    for i, x in n["records"].items():
        if x["value"] is None:
            continue
        assert s["sha"](root.parent / f"roi-{i}.png") == x["sha"]
        info[i] = dict(value=x["value"], time=round(loc[i]["us"] / 1e6, 3))
    for r in q["rows"]:
        r["value"] = int("".join(c for c in r["q"] if c.isdecimal()))
        assert all(str(i) in info for key in ("top", "clean", "index") for i in r[key])
    out = Path(mkdtemp(dir=root, prefix="review-"))
    (out / "index.html").write_text(
        PAGE.replace(
            "=DATA,",
            "=" + json.dumps(dict(rows=q["rows"], info=info)).replace("<", "\\u003c") + ",",
        ),
        encoding="utf8",
    )
    print(out)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
