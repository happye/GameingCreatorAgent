"""Local post-review page. Use only after blind observations are sealed."""

import hashlib
import json
from html import escape
from pathlib import Path

W = Path(".cache/scratch/shot95")


def load(p):
    raw = p.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == Path(str(p) + ".sha256").read_text().strip()
    return json.loads(raw)


def main():
    r = load(W / "r03.json")
    v = load(W / "v02.json")["results"]
    cuts = json.loads((W.parent / "observations/cuts.json").read_bytes())
    cases = json.loads((W / "cases.json").read_bytes())
    page = [
        """<!doctype html><meta charset=utf-8><title>选镜复盘 · R03 和 V02</title>
<style>body{max-width:1100px;margin:3em auto;padding:0 3%;color:#243453;background:#f4f6fa;font:16px/1.7 system-ui}
article,table,details{background:white;padding:16px;border-radius:12px;margin:12px 0}button,summary{cursor:pointer}
button{padding:10px;border:0;border-radius:6px;background:#126761;color:white;margin:4px}
video,img{width:100%;max-width:740px;display:block;border-radius:10px}table{width:100%}td,th{text-align:left;border-bottom:1px solid #ddd}
</style><h1>选镜复盘 · R03 和 V02</h1>仅供独立看片后复盘。旧位置和切点都不能代替动作判断。
<h2>两处漏题的原始采样帧</h2>"""
    ]
    for c in cases:
        if c["text"] not in ("冰山旁的冰晶平台", "花园里的紫色房子"):
            continue
        mf = Path(cuts[c["group"].split("-")[0]]["manifest"])
        data = json.loads(mf.read_bytes())
        assert data["media"]["sha256"] == c["source"]
        f = next(x for x in data["images"] if x["sourceUs"] == c["times"][0])
        p = mf.parent / f["path"]
        assert hashlib.sha256(p.read_bytes()).hexdigest() == f["sha256"]
        desc = (
            " / ".join(s for e in r["evidence"][c["text"]] for s in e["facts"])
            or "没有事件覆盖这个时刻"
        )
        page.append(
            f'<article><b>{escape(c["text"])} · {f["sourceUs"] / 1e6:g} 秒</b><img src="{p.resolve().as_uri()}">同源事件记录　{escape(desc)}</article>'
        )
    page.append(
        "<h2>R03 · 旧位置排名</h2>横线表示前十未覆盖。原检索含已有对白。<table><tr><th>题目<th>检索<th>原检索<th>移除对白<th>加 OCR<th>扩词<th>合并"
    )
    for x in r["rows"]:
        if not x["ranks"]:
            continue
        page.append(
            f"<tr><td>{escape(x['query'])}<td>{'混合' if x['mode'] == 'hybrid' else 'E5'}"
            + "".join(f"<td>{i or '—'}" for i in x["ranks"].values())
        )
    page.append(
        "</table><h2>V02 · 同预算下移动的取样点</h2>选择时间点查看对应原片。播放器定位可能有帧误差，以实验保存的时间戳为准。"
    )
    for k, g in v.items():
        mf = Path(cuts[k]["manifest"])
        assert hashlib.sha256(mf.read_bytes()).hexdigest() == g["manifest"]
        media = json.loads(mf.read_bytes())["media"]
        moved = [
            (a, b)
            for a, b in zip(
                g["variants"]["fixed"]["times"], g["variants"]["missingGuard"]["times"], strict=True
            )
            if a != b
        ]
        if not moved:
            continue
        src = Path(media["sourcePath"])
        page.append(
            f'<article>{escape(src.name)}<video controls muted preload="metadata" src="{src.as_uri()}"></video>'
        )
        for a, b in moved:
            page.append("<div>")
            for name, t in [("原位置", a), ("补拍位置", b)]:
                page.append(
                    f"""<button onclick="const v=this.closest('article').querySelector('video');v.pause();v.currentTime={t / 1e6}">{name} {t / 1e6:.3f} 秒</button>"""
                )
            page.append("</div>")
        page.append("</article>")
    (W / "R03-V02.html").write_text("".join(page), encoding="utf8")


if __name__ == "__main__":
    main()
