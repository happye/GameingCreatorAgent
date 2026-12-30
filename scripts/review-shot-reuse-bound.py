"""Explain relaxed T02 coverage and the source intervals behind each certificate."""

import runpy
import sys
from html import escape
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read = s["read"]
sha = s["sha"]


def main(root):
    data = read(root / "capacity.json")
    repeat = read(root.parent / "repeat.json")
    drafts = read(root.parents[1] / "drafts.json")
    assert data["source"] == sha(root.parent / "repeat.json") and repeat["input"] == sha(
        root.parents[1] / "drafts.json"
    )
    games = dict(atom="代号 Atom", town="心动小镇", nikki="无限暖暖")
    labels = dict(
        fixed="原诊断片",
        oneSecond="只移一秒",
        anchor="保留事件，自由移剪点",
        pool="原两路候选",
        free="任取合格原片",
    )
    page = [
        """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>现有素材至少会重复多久</title>
 <style>body{max-width:1000px;margin:auto;padding:3%;font:17px/1.7 system-ui;background:#f6f8fb;color:#23334a}td,th{padding:10px;border-bottom:1px solid #cdd7e4;text-align:right}td:first-child{text-align:left}table{width:100%;background:white}details{background:white;margin:8px auto;padding:12px}summary{cursor:pointer;color:#135681}b{color:#9e3524}</style>
 <h1>现有素材至少会重复多久</h1>
 <p>保留三稿已有画面的 81 句和每句时长。暖暖以两处拾取修订版为起点，缺镜的 5 句不计入。表里统计所有重复，单位为秒。<b>只有第一行来自原诊断片，其余各行都是乐观下限，不能当作剪辑结果。</b></p>
 <table><tr><th>取景范围</th><th>代号 Atom</th><th>心动小镇</th><th>无限暖暖</th><th>三稿合计</th></tr>"""
    ]
    for mode, title in labels.items():
        values = [data["rows"][k][mode]["repeatLower"] / 1e6 for k in games]
        page.append(
            f"<tr><td>{title}</td>"
            + "".join(f"<td>{v:.2f}</td>" for v in [*values, sum(values)])
            + "</tr>"
        )
    total = sum(data["rows"][g]["fixed"]["repeatLower"] for g in games) / 1e6
    free = sum(data["rows"][g]["free"]["repeatLower"] for g in games) / 1e6
    page.append(f"""</table><p>若要求全部重复降两成，需要压到 {total * 0.8:.2f} 秒。就算任意拆开全部合格原片，仍差 {free - total * 0.8:.2f} 秒。正式指标只算无意重放，还要核对回放用途和镜头质量。</p>
 <p>每种方案都允许把一句话拆成很多片段，每个原片时刻只贡献一次新画面。保留事件时只需覆盖原来可见的事件部分。候选方案允许换事件，沿用候选给出的取景区间。两类限制分别计算，不保证谁更宽。中间三档锁定暖暖第 16、31 句。</p>
 <h2>哪些句子挤在同一批素材里</h2><p>每组列出足以证明下限的一组句子。它们可用的原片区间去掉重叠后比口播短，差额只能重复。即使换掉其他句子，也消不掉这部分差额。</p>""")
    for game, label in games.items():
        plan = drafts["games"][game]
        assets = {v["sha256"]: Path(v["sourcePath"]) for v in plan["sources"].values()}
        for digest, path in assets.items():
            assert sha(path) == digest
        for mode, title in labels.items():
            row = data["rows"][game][mode]
            assert row["claim"] - sum(b - a for _, a, b in row["intervals"]) == row["repeatLower"]
            page.append(
                f"<details><summary>{label} · {title} · {len(row['lines'])} 句需要 {row['claim'] / 1e6:.2f} 秒，可用 {row['available'] / 1e6:.2f} 秒</summary>"
            )
            for k, a, b in row["intervals"]:
                url = assets[k].resolve().as_uri()
                page.append(
                    f'<a href="{url}#t={a / 1e6},{b / 1e6}">{escape(assets[k].name)} · {a / 1e6:.3f}–{b / 1e6:.3f} 秒</a><br>'
                )
            for i in row["lines"]:
                page.append(f"<p>第 {i} 句 · {escape(plan['lines'][i - 1]['text'])}</p>")
            page.append("</details>")
    (root / "index.html").write_text("".join(page), encoding="utf8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
