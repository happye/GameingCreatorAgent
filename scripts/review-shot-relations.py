"""Review the exact archived images alongside motion evidence, offline."""

import json
import runpy
import sys
from html import escape
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("compare-shot-relations.py")))
lib = s["lib"]
arms = dict(
    clip="整段", event="同一事件", clause="同一分句", relation="分句加方向", fact="同条描述内衔接"
)


def table(checks):
    out = ["<table><thead><tr><th>依据范围<th>仍缺什么</tr></thead>"]
    for arm, name in arms.items():
        items = [
            c["label"] + " · " + "、".join(c["missing"][arm]) for c in checks if c["missing"][arm]
        ]
        value = " / ".join(items) if items else "已找到对应文字"
        out.append(f"<tr><td>{name}<td>{escape(value)}</tr>")
    out.append("</table>")
    return "".join(out)


def main(folder):
    d = s["verified"](folder / "relations.json")
    assert d["source"] == lib["sha"](folder.parent / "actions.json")
    old = {x["id"]: x for x in s["script"]("compare-shot-choice")["legacy"]()}
    page = [
        """<!doctype html><meta charset=utf-8><title>主体、方向和结果</title>
 <style>body{max-width:1100px;margin:2em auto;font:16px/1.6 system-ui;color:#182e45;background:#edf2f7}section{padding:22px;background:white;border-radius:12px;margin:12px 0}a{color:#05655c}select{width:100%;padding:12px;font:inherit}div{display:flex;gap:8px}img{width:100%}figure{margin:0;width:33%}table{width:100%;border-collapse:collapse}td,th{padding:7px;text-align:left;border-bottom:1px solid #ddd}summary{padding:10px 0;cursor:pointer}small{color:#536673}</style>
 <h1>主体、方向和结果</h1><p>先看原片，再核对动作。文字齐全仍可能认错人物或因果。这里保留历史片段，部分来源今天只能预览。</p>
 <select onchange="document.querySelectorAll('section').forEach((s,i)=>s.hidden=i!==this.selectedIndex)">"""
    ]
    options = []
    panels = []
    for x in sorted(
        d["legacy"], key=lambda x: (x["id"] not in ["S27", "S32", "S45", "S31"], x["id"])
    ):
        r = old[x["id"]]
        assert r["text"] == x["text"]
        c = r["clip"]
        proj = Path(
            json.loads(
                (Path(".cache/scratch/observations") / f"{r['game']}-vectors.json").read_bytes()
            )["project"]
        )
        mf = proj / "runs" / c["runId"] / "media/media-manifest.json"
        m = json.loads(mf.read_bytes())
        src = Path(m["media"]["sourcePath"])
        assert lib["sha"](src) == c["sourceSha256"] == m["media"]["sha256"]
        images = {a["sourceUs"]: a for a in m["images"]}
        options.append(f"<option>{x['id']}　{escape(x['text'][:56])}</option>")
        a, b = c["startUs"] / 1e6, c["endUs"] / 1e6
        panel = [
            "<section hidden>" if panels else "<section>",
            f'<p>{escape(x["text"])}</p><a href="{src.resolve().as_uri()}#t={a},{b}">播放原片 {a:.3f}–{b:.3f} 秒</a><div>',
        ]
        for us, h in r["frames"]:
            p = mf.parent / images[us]["path"]
            assert lib["sha"](p) == h
            uri = p.resolve().as_uri()
            panel.append(
                f'<figure><a href="{uri}"><img alt="历史核对帧" src="{uri}"></a>{us / 1e6:.3f} 秒</figure>'
            )
        panel += [
            "</div>",
            table(x["checks"]),
            "<details><summary>核对证据原句及三次历史判断</summary>",
        ]
        for check in x["checks"]:
            panel.append(f"<strong>{check['label']}</strong>")
            for k, v in check["proof"]["event"].items():
                panel.append(f"<p>{k}　{escape(v)}</p>")
        panel.append(
            "<p>单独 / 同组 / 倒序　"
            + " / ".join(r["votes"][k] for k in ("one", "fixed", "reverse"))
            + "</p></details></section>"
        )
        panels.append("".join(panel))
    page += options + ["</select>"] + panels
    page += ["<h2>本轮锁稿对应行</h2><p>按同一事件去重。点击行可查每个候选的动作缺项。</p>"]
    for r in d["rows"]:
        page.append(
            f"<details><summary>{escape(r['game'])} · 第 {r['line']} 句 · {len(r['options'])} 个候选　{escape(r['text'][:32])}</summary>"
        )
        for opt in r["options"]:
            c = opt["clip"]
            page.append(
                f"<p>{'现选' if r['chosen'] == opt['event'] else '候选'}　{c['sourceSha256'][:8]} · {c['startUs'] / 1e6:.3f}–{c['endUs'] / 1e6:.3f} 秒</p>"
                + table(opt["checks"])
            )
        page.append("</details>")
    (folder / "index.html").write_text("".join(page), encoding="utf8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
