"""Local review and per-line recovery list for the locked draft study."""

import json
import runpy
import sys
from html import escape
from pathlib import Path

sha = runpy.run_path(str(Path(__file__).with_name("probe-shot-library.py")))["sha"]


def verified(path):
    assert sha(path) == path.with_suffix(".sha256").read_text()
    return json.loads(path.read_bytes())


def clip(hit, data):
    if not hit:
        return "无可裁镜头"
    c = hit["clip"]
    source = Path(data["sources"][c["runId"]]["sourcePath"])
    a, b = c["startUs"] / 1e6, c["endUs"] / 1e6
    mode = "混合" if hit["mode"] == "hybrid" else "语义"
    return f'<a href="{source.resolve().as_uri()}#t={a},{b}">{mode}第 {hit["rank"]} 位 · {escape(source.name)} · {a:.3f}–{b:.3f} 秒</a>'


def reason(line):
    b = line["B"]
    hit = b["pick"]
    if not hit:
        return "两路前十均无可裁片段"
    if line["C"].get("ids") and not line["C"].get("accepted"):
        return "旧审片未通过，优先换镜"
    if hit["missing"]:
        return "待查动作 " + "、".join(hit["missing"])
    if hit["hold"]:
        return "现有文字不足以确认，需看原片"
    return "文字初筛有依据，仍需看原片"


def main(folder):
    path = folder / "drafts.json"
    d = verified(path)
    page = [
        """<!doctype html><meta charset=utf-8><title>三稿逐句复盘</title><style>body{margin:auto;max-width:1320px;font:16px/1.6 system-ui;background:#eef3f6;color:#172a40;padding:16px}select,button{padding:9px;font:inherit;border-radius:8px;border:1px solid #afbec9;background:white;cursor:pointer}button{background:#174c58;color:white}main{display:grid;grid-template-columns:1.1fr 1fr;gap:16px}aside{position:sticky;top:12px;align-self:start}video{display:block;width:100%;border-radius:12px}article,aside{background:white;border-radius:14px;margin:10px 0;padding:16px}a{color:#086862}article.active{outline:3px solid #03817d}b{color:#a23e19}#caption{min-height:84px;font-size:18px}small{color:#455b70}@media(max-width:820px){main{display:block}aside{position:static}}</style><h1>三稿逐句复盘</h1><p>诊断片保留锁稿与原口播。灰蓝画面代表缺镜。A 为工作台普通按稿，B 为两路文本检索回放，C 只核对已有同句同区间回执。没有回执的句子尚未审片。</p><select id="game"><option value="town">心动小镇</option><option value="atom">代号 Atom</option><option value="nikki">无限暖暖</option></select> <select id="filter"><option value="all">全部句子</option><option value="gap">缺镜与已知错配</option><option value="replace">改过首选</option></select> <a href="补拍单.md">查看补拍单</a><main><aside><video id="player" controls preload="metadata"></video><p id="caption"></p><button id="jump">定位当前句</button> <span id="stat"></span></aside><div>"""
    ]
    names = dict(nikki="无限暖暖", atom="代号 Atom", town="心动小镇")
    gaps = [
        "# 三稿补拍与换镜清单",
        "",
        "只列两路都无可裁镜头或旧审片已否决的行。优先检查同游戏库存与失败分析范围，再决定是否补拍。其余行仍待核。",
    ]
    for key, data in d["games"].items():
        report = verified(folder / (key + ".json"))
        assert report["input"] == sha(path) and report["video"] == sha(folder / (key + ".mp4"))
        page.append(f'<section id="{key}" hidden>')
        for i, line in enumerate(data["lines"], 1):
            a, b, c = line["A"], line["B"], line["C"]
            first, h = b["first"], b["pick"]
            gap = not h or bool(c.get("ids") and not c.get("accepted"))
            text = escape(line["text"])
            start, end = [x / 22050 for x in line["samples"]]
            left = line["offset"] / 30
            right = left + line["frames"] / 30
            reason_text = escape(reason(line))
            if gap:
                gaps += [
                    "",
                    f"## {names[key]} 第 {i} 句 · {left:.3f}–{right:.3f} 秒",
                    line["text"].strip(),
                    reason(line),
                    f"需要核实的画面　{read_need(key, i)}",
                ]
            facts = " / ".join(h["facts"]) if h else ""
            repeat = h["repeatUs"] / 1e6 if h else 0
            action = "改选" if first != h else "保留首选" if h else "缺镜"
            page.append(
                f'''<article data-start="{left}" data-end="{right}" data-gap="{int(gap)}" data-replace="{int(first != h)}"><button onclick="seek({left})">第 {i} 句</button> <small>口播 {start:.3f}–{end:.3f} 秒 · 画面 {left:.3f}–{right:.3f} 秒</small><p>{text}</p><b>{reason_text}</b><br>B {action}　{clip(h, data)}<br>C　{escape(c["reason"])} {escape(" ".join(c.get("ids", [])))}<details><summary>首选和判断依据</summary>A　{escape(a["term"])} · {escape(a["outcome"])}，查过 {a["checked"]} 条<br>B 首选　{clip(first, data)}<br>查询 {len(b["trace"])} 轮，优先减少缺失动作，再看证据、重复与名次。本句重复 {repeat:.2f} 秒。<p>{escape(facts)}</p></details></article>'''
            )
        page.append("</section>")
    page.append("""</div></main><script>
const $=id=>document.getElementById(id),v=$('player'),g=$('game'),filter=$('filter');let rows=[],active;
function show(){let n=0;for(let r of rows){r.hidden=filter.value!=='all'&&r.dataset[filter.value]!=='1';if(!r.hidden)n++}$('stat').textContent='显示 '+n+' / '+rows.length+' 句'}
function update(){let r=rows.find(x=>+x.dataset.start<=v.currentTime+0.000001&&v.currentTime+0.000001<+x.dataset.end);if(r&&r!==active){active?.classList.remove('active');active=r;r.classList.add('active');$('caption').textContent=r.querySelector('p').textContent}}
function change(){v.pause();document.querySelectorAll('section').forEach(s=>s.hidden=s.id!==g.value);rows=Array.from($(g.value).children);v.src=g.value+'.mp4';show();update()}
function seek(t){v.currentTime=t;v.play()}
$('jump').onclick=()=>{filter.value='all';show();active?.scrollIntoView({block:'center'})};g.onchange=change;filter.onchange=show;v.ontimeupdate=update;v.onloadedmetadata=update;change()
</script>""")
    (folder / "index.html").write_text("".join(page), encoding="utf8")
    (folder / "补拍单.md").write_text("\n".join(gaps) + "\n", encoding="utf8")


def read_need(key, i):
    p = Path(".cache/scratch/observations") / f"black22-{key}-plan.json"
    return json.loads(p.read_bytes())["rows"][i - 1]["need"]


if __name__ == "__main__":
    main(Path(sys.argv[1]))
