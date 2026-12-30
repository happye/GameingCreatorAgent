"""Offline inspection of the same frame under seven OCR input recipes."""

import runpy
import sys
from html import escape
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("score-shot-name-variants.py")))
verified = s["verified"]
sha = s["lib"]["sha"]
labels = {**s["LABELS"], "single": "原帧直接裁字", "aligned": "邻帧均值"}


def main(root):
    report = verified(root / "joint.json")
    parent = root.parent
    assert sha(parent / "readback.json") == report["readback"]
    other = parent / report["temporal"]
    sources = {}
    for key, digest in report["inputs"].items():
        path = (root if key in s["LABELS"] else other) / (key + ".json")
        assert sha(path) == digest
        data = verified(path)
        sources[key] = {
            (r["video"], r["line"], r["frame"]): (
                i,
                r,
                data["readings"][i] if "readings" in data else r,
            )
            for i, r in enumerate(data["rows"])
        }
    out = [
        """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>奇想星 · 同帧对照</title>
 <style>body{margin:3% auto;width:94%;max-width:1240px;background:#111827;color:#e5e7eb;font:16px/1.65 system-ui}button,select{padding:8px;margin:4px;background:#28354b;color:white;border:1px solid #617086}table{border-collapse:collapse;width:100%}td,th{padding:6px;border-bottom:1px solid #334155;text-align:left}section{display:grid;grid-template-columns:repeat(auto-fit,minmax(275px,1fr));gap:10px}article{padding:10px;background:#1f2937}img{width:100%;height:132px;object-fit:contain;background:black}b{color:#5eead4}small{color:#cbd5e1}</style>
 <h1>奇想星 · 同帧对照</h1><p>每秒抽两帧，起点依次挪一帧。表中每格为 15 种起点里名称在前、计数随后读对的次数。点击分数查看该段。下方逐帧显示全部定位结果，青色表示读到完整名称。</p><table><tr><th>片段 / 第几句</th>"""
    ]
    out.extend(f"<th>{x}</th>" for x in labels.values())
    out.append("</tr>")
    for i, case in enumerate(report["results"]["base"]):
        video, line = case["video"], case["line"]
        tag = "正例" if case["target"] else "负例"
        out.append(f"<tr><td>{escape(video)} · {line} {tag}</td>")
        for key in labels:
            c = report["results"][key][i]
            out.append(
                f"""<td><button onclick="jump('{video}-{line}')">{c["paired"]}</button></td>"""
            )
        out.append("</tr>")
    out.append(
        """</table><h2>查看逐帧差异</h2><select id="which" onchange="show()"></select><button onclick="move(-1)">上一帧</button><button onclick="move(1)">下一帧</button><p id="info"></p>"""
    )
    options = []
    for ident, (_, r, _) in sources["wide"].items():
        video, line, frame = ident
        cards = []
        flags = []
        for key, label in labels.items():
            if key == "base":
                path = "../" + r["image"]
                lines = r["base"]
                digest = r["parent"]
            else:
                j, meta, record = sources[key][ident]
                path = (
                    f"{key}/{r['image']}"
                    if key in s["LABELS"]
                    else f"../{other.name}/{key}/{j:04d}.jpg"
                )
                lines = record["lines"]
                digest = record["sha"]
                if key == "aligned":
                    label += f" · {meta['contributors']} 帧"
            assert sha(root / path) == digest
            hit = any(s["exact"](x) for x in lines)
            flags.append(hit)
            title = f"<b>{label} ✓</b>" if hit else label
            cards.append(
                f"""<article>{title}<img src="{escape(path)}" alt="{label}">{escape(" / ".join(lines) or "未读到文字")}</article>"""
            )
        tag = (
            "新增"
            if flags[-2] and not flags[0]
            else "漏读"
            if flags[0] and not flags[-2]
            else "一致"
        )
        options.append(
            f'<option data-id="{video}-{line}">{video} · 第 {line} 句 · 帧 {frame} · 直接裁字{tag}</option>'
        )
        out.append("<template><section>" + "".join(cards) + "</section></template>")

    out.append("""<div id="panel"></div><script>
 const sel=document.querySelector('#which'),all=document.querySelectorAll('template');
 function show(){document.querySelector('#panel').replaceChildren(all[sel.selectedIndex].content.cloneNode(true))}
 function move(d){sel.selectedIndex=(sel.selectedIndex+d+all.length)%all.length;show()}
 function jump(id){let i=[...sel.options].findIndex(o=>o.dataset.id===id);if(i<0)return;sel.selectedIndex=i;show();sel.scrollIntoView()}
 show()</script></html>""")
    page = "".join(out).replace("</select>", "".join(options) + "</select>")
    (root / "index.html").write_text(page, encoding="utf8")
    print(len(options))


if __name__ == "__main__":
    for arg in sys.argv[1:]:
        main(Path(arg))
