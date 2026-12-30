"""Browse the changed source intervals, the two full exports, and individual OCR witnesses."""

import json
import runpy
import sys
from collections import Counter
from pathlib import Path

t = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))
verified = t["verified"]
sha = t["sha"]


def classify(r):
    if r["name"]:
        return "name"
    a, b = r["left"], r["right"]
    if a and b:
        return "ok" if int(b) - int(a) == 1 else "conflict"
    return "empty"


def matched(rows):
    return any(
        classify(a) == "name"
        and classify(b) == "ok"
        and 0 < b["frame"] - a["frame"] <= 45
        and a["video"] == b["video"]
        and a["line"] == b["line"]
        for a in rows
        for b in rows
    )


def main(merged, dense, draft):
    rep = merged.parent
    loc = rep.parent
    scope = verified(dense / "scope.json")
    assert scope["readback"] == sha(dense / "readback.json") and scope["revision"] == sha(
        merged / "merged.json"
    )
    data = verified(dense / "readback.json")
    raw = t["inputs"](draft)
    rec = verified(rep / "repairs.json")
    assert rec["receipt"] == sha(loc / rec["readback"] / "readback.json")
    clips = verified(loc / rec["readback"] / "readback.json")["inputs"]
    full = {
        "merged": merged / "nikki.mp4",
        "draft": draft / "nikki.mp4",
        "history": raw["history"][0],
    }
    assert all(data["inputs"][k] == sha(full[k]) for k in ("merged", "draft"))
    assert all(sha(rep / (name + ".mp4")) == digest for name, digest in clips.items())
    labels = dict(
        history31base="历史剪点",
        history31="保留完整变化",
        draft16base="原剪点",
        draft16="提前取景",
        draft31base="原剪点",
        draft31="提前取景",
        draft31alt="更换拾取镜头",
    )
    sources = {k: p.resolve().as_uri() for k, p in full.items()}
    sources.update({k: (rep / (k + ".mp4")).resolve().as_uri() for k in clips})
    page = [
        """<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>暖暖 · 剪点复盘</title>
 <style>body{margin:auto;max-width:1140px;font:16px/1.6 system-ui;background:#f3f6f8;color:#18334b;padding:16px}main{display:grid;grid-template-columns:1.7fr 1fr;gap:14px}section,article{background:white;border-radius:16px;padding:16px;margin:10px 0}video{width:100%;background:#122131;border-radius:10px}button{border:0;border-radius:7px;padding:8px 12px;font:inherit;margin:3px;background:#e6edf4;color:#173455;cursor:pointer}button.on{background:#0b695d;color:white}b{color:#00685b}h1,h2,h3{line-height:1.2}figure{margin:6px 0}img{width:100%;max-width:340px}.chip{padding:0;width:11px;height:30px;background:#dce3ec;margin:1px;border-radius:3px}.name{background:#9a5ce3}.ok{background:#018775}.conflict{background:#d2631b}.strip{display:flex}.strip>*{flex:1}small{color:#49637b}#status{min-height:32px} @media(max-width:780px){main{display:block}}</style>
 <h1>暖暖 · 剪点复盘</h1><p>两条 173.6 秒诊断片只改第 16、31 句的取景。另列历史成片作为参照，历史版的画面规格和混音不同。两条诊断片仍保留五处缺镜。</p>
 <main><section><video id="player" controls preload="metadata"></video><p id="status"></p><button onclick="seekLine(16)">第 16 句</button><button onclick="seekLine(31)">第 31 句</button>
 <p><button data-video="draft">原诊断片</button><button data-video="merged">修订诊断片</button><button data-video="history">历史成片</button></p></section><article><h2>短片对照</h2>同一行的按钮使用相同口播。短片以 720p 导出，便于和 540p 的诊断片比较。"""
    ]
    for title, group in [
        ("历史第 31 句", ["history31base", "history31"]),
        ("诊断第 16 句", ["draft16base", "draft16"]),
        ("诊断第 31 句", ["draft31base", "draft31", "draft31alt"]),
    ]:
        page.append(
            f"<h3>{title}</h3>"
            + "".join(f'<button data-video="{k}">{labels[k]}</button>' for k in group)
        )
    page.append(
        """</article></main><h2>逐帧读数</h2><p>紫色为奇想星 ×1，绿色为计数相差 1，橙色为读数冲突。灰色表示没有完整读数。点任意一格，回到那一帧。颜色仅反映本机识别结果。</p>"""
    )
    summary = []
    for line in (16, 31):
        for k, label in (("draft", "原诊断片"), ("merged", "修订诊断片")):
            rows = [r for r in data["rows"] if r["video"] == k and r["line"] == line]
            assert len(rows) == raw["draft"][1][line - 1]["frames"]
            counts = Counter(map(classify, rows))
            phases = {
                step: sum(matched(rows[offset::step]) for offset in range(step))
                for step in (15, 10, 6, 5, 3, 2, 1)
            }
            summary.append(dict(line=line, key=k, counts=counts, phases=phases))
            page.append(
                f'<section><b>{label} · 第 {line} 句</b>　物品名 {counts["name"]} 帧，计数相差 1 共 {counts["ok"]} 帧，冲突 {counts["conflict"]} 帧<div class="strip">'
            )
            for row in rows:
                f = row["frame"]
                page.append(
                    f'<button class="chip {classify(row)}" onclick="atFrame(\'{k}\',{f})" title="第 {f} 帧"></button>'
                )
            page.append(f"</div>每半秒一次，15 种采样起点中有 {phases[15]} 种读齐。<br>")
            for code in ("name", "ok", "conflict"):
                r = next((r for r in rows if classify(r) == code), None)
                if not r:
                    continue
                img = dense / f"{k}-{line}-{r['index']}-line.jpg"
                page.append(f'<img src="{img.resolve().as_uri()}" alt="采样帧 {r["frame"]}">')
            page.append("</section>")
    page.append(
        """<script>
 const urls=URLS,player=document.getElementById("player"),msg=document.getElementById("status");
 let current="",line=16;
 function show(k,time,play=false){
 const apply=()=>{player.currentTime=Math.max(0,Math.min(time,player.duration-.04));if(play)player.play()};
 player.pause();player.onloadedmetadata=null;
 if(k!==current){current=k;player.onloadedmetadata=apply;player.src=urls[k]}else apply();
 document.querySelectorAll("[data-video]").forEach(b=>b.classList.toggle("on",b.dataset.video===k));
 msg.textContent=document.querySelector('[data-video="'+k+'"]').textContent+" · "+(full(k)?"整片":"短片")}
 const full=k=>["merged","draft","history"].includes(k);
 function seekLine(i){line=i;show(full(current)?current:"merged",i===16?3055/30:157.5)}
 function atFrame(k,n){show(k,(n+.1)/30);player.scrollIntoView({block:"center"})}
 document.querySelectorAll("[data-video]").forEach(b=>b.onclick=()=>{let k=b.dataset.video;show(k,full(k)?(full(current)?player.currentTime:line===16?3055/30:157.5):0,!player.paused)});
 show("merged",3055/30)
 </script></html>""".replace("URLS", json.dumps(sources))
    )
    (merged / "index.html").write_text("".join(page), encoding="utf8")
    t["lib"]["save"](
        merged / "summary.json",
        dict(schemaVersion=1, scope=sha(dense / "scope.json"), summary=summary),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
