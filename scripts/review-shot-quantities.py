"""Review quantity claims next to the actual B draft and the archived supporting text."""

import runpy
import sys
from fractions import Fraction
from html import escape
from pathlib import Path

import av

tools = runpy.run_path(str(Path(__file__).with_name("review-shot-drafts.py")))
read, sha = tools["verified"], tools["sha"]


def main(root):
    data = read(root / "review.json")
    folder = root.parent
    scripts = read(folder / "drafts.json")
    assert data["drafts"] == sha(folder / "drafts.json")
    names = dict(nikki="无限暖暖", town="心动小镇", atom="代号 Atom")
    page = [
        """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>逐句核对数量</title>
 <style>body{margin:auto;padding:2%;max-width:1100px;font:16px/1.65 system-ui;color:#1d2c41;background:#edf2f8}article{background:white;padding:18px;margin:20px auto;border-radius:14px}img{width:32.8%}a{color:#175a90}b{color:#a33d19}summary{cursor:pointer}</style>
 <h1>数量和对象对得上吗</h1><p>每句展示诊断片开头、中间和结尾。点击片段回看动作。下面只查已有文字，缺字还须看原片。数字相同的提示可能只是“一名角色”之类的描述。</p>"""
    ]
    for game, plan in scripts["games"].items():
        rows = [x for x in data["rows"] if x["game"] == game]
        if not rows:
            continue
        report = read(folder / (game + ".json"))
        video = folder / (game + ".mp4")
        assert report["input"] == data["drafts"] and report["video"] == sha(video)
        wanted = {r["offset"] + n for r in rows for n in (0, r["frames"] // 2, r["frames"] - 1)}
        with av.open(str(video)) as src:
            for j, frame in enumerate(src.decode(video=0)):
                if j not in wanted:
                    continue
                assert frame.pts * frame.time_base * 30 == j
                enc = av.CodecContext.create("mjpeg", "w")
                enc.width, enc.height = 480, 270
                enc.pix_fmt = "yuvj420p"
                enc.time_base = Fraction(1, 30)
                (root / f"{game}-{j}.jpg").write_bytes(
                    bytes(enc.encode(frame.reformat(width=480, height=270, format=enc.pix_fmt))[0])
                )
                wanted.remove(j)
                if not wanted:
                    break
        assert not wanted
        for row in rows:
            n = row["line"]
            line = plan["lines"][n - 1]
            assert all(line[k] == row[k] for k in ("text", "offset", "frames"))
            a, b = row["offset"], row["offset"] + row["frames"]
            page.append(
                f'<article><h2>{names[game]} · 第 {n} 句</h2><p>{escape(line["text"])}</p><a href="{video.resolve().as_uri()}#t={a / 30},{b / 30}">回看诊断片 {a / 30:.2f}–{b / 30:.2f} 秒</a>　'
                + tools["clip"](line["B"]["pick"], plan)
                + "<p>"
            )
            for j in (a, a + row["frames"] // 2, b - 1):
                page.append(f'<img alt="帧 {j}" src="{game}-{j}.jpg">')
            page.append("</p>")
            for i, claim in enumerate(row["claims"]):
                checks = [x["checks"][i] for x in row["candidates"]]
                num, unit, obj = [sum(x["level"] >= k for x in checks) for k in (1, 2, 3)]
                quotes = "".join(f"<li>{escape(x['quote'])}</li>" for x in checks if x["level"])
                page.append(
                    f"<p><b>{escape(claim['mention'])}</b> · {len(checks)} 个候选中数字相同 {num} 个，量词也相同 {unit} 个，对象也相同 {obj} 个。</p>"
                )
                if quotes:
                    page.append(
                        f"<details><summary>查看数字出现在哪里</summary><ul>{quotes}</ul></details>"
                    )
            if line["B"]["pick"]:
                page.append(
                    "<p>当前镜头的旧描述 · " + escape(" ".join(line["B"]["pick"]["facts"])) + "</p>"
                )
            page.append("</article>")
    (root / "index.html").write_text("".join(page), encoding="utf8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
