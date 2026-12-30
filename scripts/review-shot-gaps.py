"""Trace failures to retrieval vs trimming, with separately fenced original-footage leads."""

import json
import runpy
import sys
import threading
from html import escape
from pathlib import Path

import httpx

from gamingcreator.ui.server import create_server


def script(name):
    return runpy.run_path(str(Path(__file__).with_name(name + ".py")))


lib = script("probe-shot-library")
verified = script("review-shot-drafts")["verified"]
NAMES = {"town": "心动小镇", "nikki": "无限暖暖", "atom": "代号 Atom"}
LEADS = {
    19: (240, 243, "有角色出手和光效，未见战斗章节标题。可另制章节卡，不能当原片自带标题。"),
    20: (247, 251, "看得到远距离攻击。无法确认是净化球，也不能证明抵消子弹。"),
    22: (251, 259, "有交战和移动，需连续回看敌方攻击及角色避开的一刻。"),
    23: (264, 270, "可见洞穴交战，未确认受伤后脱战及血量恢复。"),
    30: (279, 283, "有高低平台和连续前进、起跳画面。不能单独证明解谜。"),
}


def preview(url):
    rows = []
    with httpx.Client(base_url=url, trust_env=False, timeout=40) as client:
        for project in ("artifacts/test04", "artifacts/无限暖暖-自主导演-1218"):
            runs = (
                client.get("/api/runs", params={"project": project})
                .raise_for_status()
                .json()["runs"]
            )
            (run,) = [r for r in runs if r["sourceSha256"].startswith("d07038")]
            if (
                run["status"] != "failed"
                or not run["preparedPreview"]
                or run["completedEligible"]
                or run["searchEligible"]
            ):
                raise ValueError("source status changed")
            rows.append(
                dict(
                    project=project,
                    run=run["id"],
                    reason=run["errorCode"],
                    source=run["sourceSha256"],
                )
            )
    assert rows[0]["source"] == rows[1]["source"]
    p = Path(rows[-1]["project"]) / "runs" / rows[-1]["run"] / "media/media-manifest.json"
    data = json.loads(p.read_bytes())
    src = Path(data["media"]["sourcePath"])
    assert lib["sha"](src) == data["media"]["sha256"] == rows[-1]["source"]
    return rows, p, data, src


def main(url, scope, drafts):
    study = verified(scope / "scope.json")
    games = verified(drafts / "drafts.json")["games"]
    runs, p, data, src = preview(url)
    actions = verified(scope / "actions.json")
    assert actions["drafts"] == lib["sha"](drafts / "drafts.json")
    result = []
    page = [
        """<!doctype html><meta charset=utf-8><title>三稿缺镜追踪</title><style>body{max-width:1100px;margin:32px auto;background:#f0f3f8;color:#1d3448;font:17px/1.65 system-ui}article{background:white;border-radius:14px;margin:18px 0;padding:18px}a{color:#086762}img{width:100%;display:block}figure{margin:4px;font-size:14px}div{display:grid;grid-template-columns:repeat(4,1fr)}b{color:#a43c21}</style>
 <h1>三稿缺镜追踪</h1><p>前两路均使用锁稿对应的合格片源。下方暖暖宣传片仅供查找原片，两个项目均未通过分析。点时间段可以回看片段，点缩略图可以放大。不会把这些线索自动送进成片。</p>"""
    ]
    for game in ("town", "nikki"):
        for no, row in enumerate(games[game]["lines"], 1):
            if row["B"]["pick"] and not row["C"].get("ids"):
                continue
            q = row["text"]
            checks = {s["mode"]: s for s in study["rows"] if s["game"] == game and s["query"] == q}
            counts = [len(checks[m]["values"]["base"]["hits"]) for m in ("hybrid", "semantic")]
            assert counts == [t["returned"] for t in row["B"]["trace"]]
            cause = (
                "混合检索召回了钓鱼。三次旧审片均否决，缺少跳跃和获物的连续画面。"
                if counts[0]
                else "两路检索均未返回候选。没有进入裁剪步骤。"
            )
            assert not checks["semantic"]["positive"]
            item = dict(game=game, line=no, text=q, counts=counts, reason=cause, preview=[])
            page.append(
                f"<article><h2>{NAMES[game]} · 第 {no} 句</h2><p>{escape(q)}</p><small>混合 {counts[0]} 条 · 语义 {counts[1]} 条 · {checks['semantic']['documents']} 份文档未命中对应动作词</small><p><b>{cause}</b></p>"
            )
            if game == "town":
                page.append(
                    f'<a href="{(drafts / "town.mp4").resolve().as_uri()}#t=43.567,48.533">查看诊断片中的错配</a>'
                )
            else:
                a, b, note = LEADS[no]
                item.update(note=note, start=a, end=b)
                page.append(
                    f'<a href="{src.resolve().as_uri()}#t={a},{b}">宣传片 {a}–{b} 秒</a>　{note}<div>'
                )
                for j in range(4):
                    t = a + (b - a) * j / 4
                    frame = min(data["images"], key=lambda f: abs(f["sourceUs"] / 1e6 - t))
                    jpg = p.parent / frame["path"]
                    assert lib["sha"](jpg) == frame["sha256"]
                    item["preview"].append(frame)
                    uri = jpg.resolve().as_uri()
                    page.append(
                        f'<figure><a href="{uri}"><img src="{uri}" alt="原片帧"></a>{frame["sourceUs"] / 1e6:.3f} 秒</figure>'
                    )
                page.append("</div>")
            page.append("</article>")
            result.append(item)
    assert len(result) == 6
    lib["save"](
        scope / "gaps.json",
        dict(
            schemaVersion=1,
            runs=runs,
            scope=lib["sha"](scope / "scope.json"),
            drafts=lib["sha"](drafts / "drafts.json"),
            lines=result,
        ),
    )
    page.append(
        "<h1>入选后仍缺动作依据</h1><p>三条诊断片中，有六个片段没有找到对应动作词，一处只有部分动作。小镇第 7 句也在上面的清单里。此处只提示复看，不自动弃用。</p>"
    )
    for row in actions["lines"]:
        if row["chosen"] not in ("hold", "partial"):
            continue
        game = row["game"]
        line = games[game]["lines"][row["line"] - 1]
        hit = line["B"]["pick"]
        assert hit["event"] == row["event"]
        t = line["offset"] / 30
        end = t + line["frames"] / 30
        label = "缺少动作依据" if row["chosen"] == "hold" else "只覆盖部分动作"
        page.append(
            f'<article><a href="{(drafts / (game + ".mp4")).resolve().as_uri()}#t={t:.6f},{end:.6f}">{NAMES[game]} · 第 {row["line"]} 句</a>　<b>{label}</b><p>{escape(line["text"])}</p><details><summary>展开原镜头的画面记录</summary>{escape(" ".join(hit["facts"]))}</details></article>'
        )
    (scope / "index.html").write_text("".join(page), encoding="utf8")


if __name__ == "__main__":
    server = create_server("127.0.0.1", 0, Path.cwd())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        main(f"http://127.0.0.1:{server.server_port}", *map(Path, sys.argv[1:]))
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
