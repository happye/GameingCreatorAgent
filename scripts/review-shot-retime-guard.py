"""Local side-by-side boundary review. Each video link opens at the changed line."""

import runpy
import sys
from html import escape
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("guard-shot-retiming.py")))
sha = s["sha"]
read = s["read"]


def main(root, base):
    report = read(root / "guarded.json")
    plan = read(root / "drafts.json")
    assert report["source"] == sha(root / "drafts.json") and plan["pixels"] == sha(
        base / "pixels.json"
    )
    page = [
        """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>收回越界画面</title>
 <style>body{font:16px/1.6 system-ui;margin:auto;padding:18px;max-width:1240px;background:#f3f5fa;color:#202a42}article{padding:12px;margin-bottom:12px;background:white;border-radius:12px}img{width:49%}div{display:grid;grid-template-columns:1fr 1fr;gap:12px}a{color:#195e91}h3{margin:0}</style>
 <h1>移动剪点时多带入了哪些画面</h1>
 <p>每组展示同一对相邻输出帧。左边是最多移动一秒的版本，右边缩短了新带入的部分。点击下面的片名回看片段。亮度差可帮助定位变化，不能单独判断切换是否自然。</p>"""
    ]
    for game, r in report["results"].items():
        labels = ["移动后", "收回后"]
        videos = [base / (game + ".mp4"), root / (game + ".mp4")]
        assert list(map(sha, videos)) == [r["old"], r["video"]]
        assert all(sha(root / x["file"]) == x["sha"] for x in r["stills"])
        for e in r["checks"]:
            i = e["line"]
            q = plan["games"][game]["lines"][i - 1]["text"]
            title = "代号 Atom" if game == "atom" else "心动小镇"
            page.append(
                f"<article><h3>{title} · 第 {i} 句 · 收回 {abs(e['before'] - e['after'])} 帧</h3><p>{escape(q)}</p><div>"
            )
            for j, video in enumerate(videos):
                frame = e["boundary"]
                url = (
                    video.resolve().as_uri()
                    + f"#t={max(0, e['start'] / 30 - 0.4):.5f},{e['end'] / 30 + 0.4:.5f}"
                )
                page.append(
                    f'<section><a href="{url}">{title} · {labels[j]} · 回看前后两处剪点</a><br>'
                )
                for pos in [frame - 1, frame]:
                    page.append(f'<img alt="第 {pos} 帧" src="{game}-{j}-{pos}.jpg">')
                page.append("</section>")
            desc = "恢复原剪点" if e["peak"] is None else f"剩余新增画面最大亮度差 {e['peak']:.1f}"
            page.append(f"</div>原先新增画面最大亮度差 {e['old']:.1f}，{desc}。</article>")
    page.append(
        f'<a href="{(base / "index.html").resolve().as_uri()}">查看原诊断片和一秒档对照</a>'
    )
    (root / "index.html").write_text("".join(page), encoding="utf8")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
