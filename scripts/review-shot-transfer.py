"""Inspect the real source frames around missed short shots, including empty clock prefixes."""

import runpy
import sys
from bisect import bisect_left
from fractions import Fraction
from html import escape
from pathlib import Path

import av

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read, sha = s["read"], s["sha"]
patch = s["script"]("check-shot-retime-guard")["write_patch"]


def extract(source, origin, points, folder):
    result = {}
    with av.open(str(source)) as src:
        v = src.streams.video[0]
        for start in sorted(points):
            if start in result:
                continue
            src.seek(
                max(v.start_time or 0, int((origin + Fraction(start, 1000000)) / v.time_base)),
                stream=v,
            )
            for f in src.decode(v):
                us = int((f.pts * f.time_base - origin) * 1000000)
                if us in points and us not in result:
                    file = folder / f"{us}.jpg"
                    patch(f, file)
                    result[us] = dict(
                        pts=f.pts, timeBase=str(f.time_base), path=file.name, sha=sha(file)
                    )
                if us > start + 1500000:
                    break
    assert set(result) == points
    return result


def main(root):
    report = read(root / "preserve.json")
    controls = read(root.parent / "arms.json")
    index = read(root.parents[1] / "sources.json")
    assert report["controls"] == sha(root.parent / "arms.json") and controls["source"] == sha(
        root.parents[1] / "sources.json"
    )
    page = [
        """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>短镜头补漏</title>
 <style>body{margin:2% auto;width:95%;max-width:1240px;background:#111c2a;color:#ecf0fa;font:16px/1.65 system-ui}article{background:#1d2b3b;border-radius:10px;padding:16px;margin:18px auto}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(230px,1fr));gap:10px}img{width:100%}section{background:#0d1726;padding:6px}section.hit{outline:2px solid #7bdcc3}a{color:#88dfcb}small{display:block;color:#cad5e8}td,th{text-align:right;padding:6px;border-bottom:1px solid #59667b}td:first-child{text-align:left}</style>
 <h1>同样的取图次数，原来的镜头还能保住吗</h1>
 <p>17 条录像，按同一套切点划分。下方展示固定半秒没拍到的区间。绿框内是该区间真实存在的帧。时间为原片时钟，页面只用于查看取样，不能证明动作完整。</p>
 <table><tr><th>方法</th><th>取图</th><th>短区间命中</th><th>补到</th><th>丢失</th></tr>"""
    ]
    cases = {}
    variants = {
        "fixed": "固定",
        "missingGuard": "原补漏",
        "guard": "保留原镜",
        "guardAdd": "保留原镜再补图",
        "add": "只补图",
    }
    for mode, title in variants.items():
        values = [{**controls["rows"][k], **report["rows"][k]}[mode] for k in report["rows"]]
        metrics = [
            sum(x["count"] for x in values),
            sum(x["short"][0] for x in values),
            sum(len(x["gained"]) for x in values),
            sum(len(x["lost"]) for x in values),
        ]
        page.append(f"<tr><td>{title}</td>" + "".join(f"<td>{v}</td>" for v in metrics) + "</tr>")
    page.append(
        "</table><p>邻帧只供对照。原补漏可为了后一镜放弃前一镜。保留原镜必须在每个原有镜头里至少留一个采样点。若不存在视频帧则单列。</p>"
    )
    for key, methods in report["rows"].items():
        p = root.parents[1] / (key + ".json")
        assert sha(p) == index["records"][key]
        data = read(p)
        modes = {**controls["rows"][key], **methods}
        missed = modes["fixed"]["missed"]
        if not missed:
            continue
        times = data["times"]
        origin = Fraction(data["identity"]["origin"])
        path = Path(data["path"])
        assert sha(path) == key
        pts = [0, *data["edges"], data["identity"]["duration"]]
        examples = {}
        for j in missed:
            a, b = pts[j : j + 2]
            i = bisect_left(times, a)
            k = bisect_left(times, b)
            checks = {
                t
                for mode in variants
                for t in modes[mode]["times"]
                if a - 550000 <= t <= b + 550000
            }
            if i < len(times):
                checks.add(times[i])
            if k > i:
                checks.add(times[k - 1])
            if a > 0:
                checks.add(times[i - 1])
            if k < len(times):
                checks.add(times[k])
            examples[j] = sorted(checks)
        folder = root / key[:8]
        folder.mkdir(exist_ok=True)
        frames = extract(path, origin, set().union(*examples.values()), folder)
        cases[key] = dict(frames=frames, examples=examples)
        for j, points in examples.items():
            a, b = pts[j : j + 2]
            count = bisect_left(times, b) - bisect_left(times, a)
            start = max(0, float(origin) + (a - 900000) / 1e6)
            end = float(origin) + (b + 900000) / 1e6
            page.append(
                f'<article><h3>{escape(path.name)} · {a / 1e6:.6f}–{b / 1e6:.6f} 秒</h3><p>区间内共 {count} 帧　<a href="{path.resolve().as_uri()}#t={start},{end}">回看前后画面</a></p><main>'
            )
            for t in points:
                tags = [v for mode, v in variants.items() if t in modes[mode]["times"]]
                label = " · ".join(tags) or "邻帧"
                css = "hit" if a <= t < b else ""
                page.append(
                    f'<section class="{css}"><img alt="原帧 {frames[t]["pts"]}" src="{key[:8]}/{frames[t]["path"]}">{t / 1e6:.6f} 秒<small>{label}</small></section>'
                )
            page.append("</main></article>")
    s["lib"]["save"](
        root / "cases.json", dict(schemaVersion=1, source=sha(root / "preserve.json"), cases=cases)
    )
    (root / "index.html").write_text("".join(page), encoding="utf8")
    print(len(cases), sum(len(x["frames"]) for x in cases.values()))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
