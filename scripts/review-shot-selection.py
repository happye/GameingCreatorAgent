"""Post-review, local only. Visualize paired text probes and candidate reuse."""

import hashlib
import json
import runpy
from html import escape
from pathlib import Path

W = Path(".cache/scratch/shot95")
replay = runpy.run_path(str(Path(__file__).with_name("replay-shot-choice.py")))
verified = replay["verified"]


def uri(p, sha):
    assert hashlib.sha256(p.read_bytes()).hexdigest() == sha
    return p.resolve().as_uri()


def main():
    v = verified("v03-results")["results"]
    study = verified("s01-guard")
    t = verified("t02-ranked")
    assert t["input"] == (W / "s01-pool.json.sha256").read_text()
    assert verified("s01-pool")["input"] == (W / "s01-guard.json.sha256").read_text()
    cuts = json.loads((W.parent / "observations/cuts.json").read_bytes())
    page = [
        """<!doctype html><meta charset=utf-8><title>小字和选镜复盘</title>
<style>body{font:16px/1.65 system-ui;background:#f1f5fa;color:#1b3151;margin:auto;padding:3vw;max-width:1180px}
section,article,details{background:white;border-radius:14px;padding:16px;margin:15px 0}h2{margin-top:6px}
table{width:100%;text-align:left;border-collapse:collapse}td,th{padding:6px;border-bottom:1px solid #eee}
img{max-width:100%}a,b{color:#06675a}select,button{padding:10px;border-radius:8px;max-width:100%;font:inherit}
summary,button{cursor:pointer}.pair{display:grid;grid-template-columns:1fr 1fr;gap:12px}small{color:#526684}
@media(max-width:700px){.pair{grid-template-columns:1fr}section{overflow:auto}}</style>
<h1>小字和选镜复盘</h1>仅供独立看片后核对。数据来自本机实验，未改变正式剪辑。
<nav><a href="#digits">小字对照</a>　<a href="#reel">收竿原帧</a>　<a href="#alloc">三稿分配</a></nav>
<section id="digits"><h2>V03 · 数字和对象</h2>26 处开发读数中有 10 处奖励。局部图按已知界面位置裁切，不能推断自动找字准确率。
<table><tr><th>输入<th>张数<th>总 MB<th>数字位置相符<th>奖励名和数量相符<th>附近有其他读数"""
    ]
    labels = [
        "原图",
        "1280 高质量",
        "640 高质量",
        "1280 高压缩",
        "底部",
        "局部",
        "局部放大",
        "局部换邻帧",
        "全景加局部",
        "放大换邻帧",
        "全景加放大",
    ]
    for label, res in zip(labels, v.values(), strict=True):
        s = res["stats"]
        page.append(
            f"<tr><td>{label}<td>{s['images']}<td>{s['bytes'] / 1e6:.2f}<td>{s['match']}/26<td>{s['full']}/10<td>{s['conflict']}"
        )
    page.append("</table></section>")
    for i in sorted({s["probe"][0] for s in v["native"]["scores"]}):
        run = "8fe5041" if i < 135 else "aa2e576"
        mf = Path(cuts[run]["manifest"])
        f = json.loads(mf.read_bytes())["images"][i % 45]
        name = "display2" if i < 135 else "hud2"
        panel = verified("v03/" + name)["rows"][i]
        assert panel["parent"] == f["sha256"]
        a = uri(mf.parent / f["path"], f["sha256"])
        b = uri(W / "v03" / run / name / f"{i % 45 + 1:03}.jpg", panel["sha"])
        words = " / ".join(
            line["text"] for lng in ("en-US", "zh-Hans-CN") for line in panel[lng]["lines"]
        )
        page.append(
            f'<details><summary>{run} · {f["sourceUs"] / 1e6:.3f} 秒　原帧与放大裁区</summary><div class="pair"><img src="{a}"><img src="{b}"></div>局部 OCR　{escape(words)}</details>'
        )
    page.append(
        '<section id="reel"><h2>S01 · 码头上钓鱼收竿</h2>左侧是原首选，右侧为文本提议。请分辨拉扯、鱼出水及提示出现的时刻。<div class="pair">'
    )
    r = next(x for x in study["rows"] if x["query"] == "码头上钓鱼收竿" and x["mode"] == "semantic")
    mf = Path(cuts["60c50b8"]["manifest"])
    manifest = json.loads(mf.read_bytes())
    for rank in [1, r["pick"]]:
        c = r["checks"][rank - 1]
        assert manifest["media"]["sha256"] == c["source"]
        page.append(f"<div><b>第 {rank} 位</b>")
        for f in manifest["images"]:
            if c["start"] <= f["sourceUs"] < c["end"]:
                page.append(
                    f'<img src="{uri(mf.parent / f["path"], f["sha256"])}">{f["sourceUs"] / 1e6:.3f} 秒<br>'
                )
        page.append("</div>")
    page.append(
        '</div></section><section id="alloc"><h2>T02 · 三稿可用范围</h2>重复秒数按同源区间的累计时长减去并集计算。排名不代表正确性。<br><select onchange="document.querySelectorAll(\'article\').forEach((a,i)=>a.hidden=i!==this.selectedIndex)">'
    )
    for key in t["results"]:
        g, m = key.split("-")
        page.append(
            "<option>"
            + dict(town="心动小镇", atom="Atom", nikki="无限暖暖")[g]
            + (" · E5" if m == "semantic" else " · 混合")
            + "</option>"
        )
    page.append("</select></section>")
    for j, (key, group) in enumerate(t["results"].items()):
        g, m = key.split("-")
        rows = [
            r for r in study["rows"] if r["kind"] == "draft" and r["game"] == g and r["mode"] == m
        ]
        page.append(
            ("<article hidden>" if j else "<article>")
            + f"口播需求 {group['demandUs'] / 1e6:.2f} 秒　素材上限 {group['capacityUs'] / 1e6:.2f} 秒<table><tr><th>分配方式<th>可排入<th>采用首选<th>重复秒数"
        )
        for label, arm in zip(
            [
                "禁止重用",
                "禁止重用，少候选先排",
                "顺序分配",
                "少候选先排",
                "优先降低重复",
                "保护排名",
            ],
            group["arms"].values(),
            strict=True,
        ):
            page.append(
                f"<tr><td>{label}<td>{arm['filled']}/{len(rows)}<td>{arm['first']}<td>{arm['reused']:.2f}"
            )
        page.append("</table><h3>逐句看换镜代价</h3>")
        for i, r in enumerate(rows):
            page.append(f"<details><summary>{i + 1}　{escape(r['query'])}</summary>")
            for label, k in [
                ("顺序", "sequential"),
                ("压低重复", "penalty"),
                ("保护排名", "protected"),
            ]:
                h = group["arms"][k]["picks"][i]
                if not h:
                    page.append("没有候选")
                    break
                clip = h["clip"]
                fact = escape(" / ".join(r["checks"][h["rank"] - 1]["facts"]))
                page.append(
                    f"<p><b>{label}　第 {h['rank']} 位</b>　{clip['sourceSha256'][:8]}　{clip['startUs'] / 1e6:.2f}–{clip['endUs'] / 1e6:.2f} 秒<br>{fact}</p>"
                )
            page.append("</details>")
        page.append("</article>")
    (W / "V03-S01-T02.html").write_text("".join(page), encoding="utf8")


if __name__ == "__main__":
    main()
