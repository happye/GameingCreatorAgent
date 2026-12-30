"""Keep the re-encoded no-subtitle control beside all extracted letter regions."""

import runpy
import sys
from html import escape
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("mask-shot-subtitles.py")))
read, sha = s["read"], s["sha"]


def main(root):
    d = read(root / "strips.json")
    assert d["input"] == sha(root.parent / "retention.json")
    page = [
        """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>局部文字对照</title>
 <style>body{font:16px/1.6 system-ui;width:95%;margin:auto;background:#101926;color:#ecf2fa}main{display:grid;grid-template-columns:repeat(4,minmax(0,1fr));gap:6px}section{padding:8px;background:#23344b}img{max-width:100%;height:92px;object-fit:contain}a{color:#8adfef}small{display:block;color:#c1ccde}article{margin:16px 0}b{color:#ffce82}</style>
 <h1>局部文字对照</h1><a href="../index.html">看整帧</a>
 <p>四列取相同坐标，各放大三倍重读。与无字幕重编码版相比，灰度差为框内绝对差的平均值。整帧漏读也可能来自压缩、分词变化或识别错误。橙色标记逐句避让版仍有漏读的六处。</p>"""
    ]
    for g in sorted(d["groups"], key=lambda g: not g["variants"]["local"]["lost"]):
        label = "心动小镇" if g["game"] == "town" else "代号 Atom"
        tag = "<b> · 逐句避让仍有漏读</b>" if g["variants"]["local"]["lost"] else ""
        page.append(
            f"<article>{label} · 第 {g['line']} 句 · {g['frame'] / 30:.2f} 秒 · 原识别 {escape(g['text'])}{tag}<main>"
        )
        for key, title in [
            ("control", "无字幕"),
            ("lane0", "默认位置"),
            ("local", "逐句避让"),
            ("stable", "减少跳动"),
        ]:
            v = g["variants"][key]
            assert sha(root / v["image"]) == v["sha"]
            page.append(
                f'<section>{title}<br><img alt="{title}局部" src="{v["image"]}"><br>裁区重读 · {escape(v["text"]) or "未读到"}<small>灰度差 {v["mae"]:.2f} · 整帧漏读 {v["lost"]} 个</small></section>'
            )
        page.append("</main></article>")
    (root / "index.html").write_text("".join(page), encoding="utf8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
