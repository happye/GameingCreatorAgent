"""Present all clock partitions, retaining detector labels and separate lack of decodable frames."""

import asyncio
import runpy
import sys
from fractions import Fraction
from html import escape
from pathlib import Path

import av

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read, sha = s["read"], s["sha"]
write = s["script"]("check-shot-retime-guard")["write_patch"]


async def main(root):
    audit = read(root / "audit.json")
    data = read(root / "score.json")
    assert sha(root / "audit.json") == data["source"]
    rows = []
    for key, digest in audit["records"].items():
        p = root / (key + ".json")
        assert sha(p) == digest
        r = read(p)
        path = Path(r["path"])
        asset = await FfmpegMediaProcessor(Path.cwd()).probe(
            path, CancellationContext("frames", 120)
        )
        assert asset.sha256 == key
        origin = asset.origin_seconds
        extra = data["summary"][r["group"]]["extra"].get(key, [])
        with av.open(str(path)) as src:
            v = src.streams.video[0]
            for part in r["rows"]:
                a, b = part["start"], part["end"]
                src.seek(
                    max(v.start_time or 0, int((origin + Fraction(a, 1000000)) / v.time_base)),
                    stream=v,
                )
                images = []
                for frame in src.decode(v):
                    t = int((frame.pts * frame.time_base - origin) * 1000000)
                    if t >= b:
                        break
                    if a <= t:
                        images.append((t, frame))
                entry = dict(
                    **part,
                    group=r["group"],
                    source=key,
                    path=str(path),
                    count=len(images),
                    origin=str(origin),
                    added=False,
                )
                if not images:
                    assert part["kind"] == "prefix"
                else:
                    t, f = min(
                        images, key=lambda pair: (pair[0] not in extra, abs(2 * pair[0] - a - b))
                    )
                    pic = root / f"{key[:8]}-{a}.jpg"
                    write(f, pic)
                    entry.update(
                        pts=f.pts,
                        at=t,
                        clock=str(f.time_base),
                        image=pic.name,
                        sha=sha(pic),
                        added=t in extra,
                    )
                rows.append(entry)
    page = [
        """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>短镜头统计更正</title>
 <style>body{width:94%;max-width:1250px;margin:auto;background:#0f1a2b;color:#edf4ff;font:16px/1.6 system-ui}section{padding:14px;background:#1c2e44;border-radius:8px}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:16px}img{width:100%}b,a{color:#75e9cd}button{padding:8px;margin:4px;background:#28466a;color:white;border:1px solid #76879a}section[hidden]{display:none}small{display:block;overflow-wrap:anywhere}</style>
 <h1>短区间里，哪些是镜头</h1><p>旧四片 30 段中有 29 段被检测器标为黑场。原来多命中的 8 段全部属于黑场。另 17 条录像的 26 段包括 10 个镜头、14 段黑场和 2 段首帧前的空时间。</p>
 <p>只给遗漏的非黑场镜头补帧，取图从 4992 增至 4994，覆盖从 8/10 到 10/10。检测器保留的镜头也可能很暗。这里不评价动作是否完整。</p>
 <button onclick="show('all')">全部区间</button><button onclick="show('shot')">非黑场镜头</button><button onclick="show('black')">黑场</button><button onclick="show('prefix')">首帧之前</button><button onclick="show('added')">仅看新增</button>
 <a href="../index.html">查看按边界切分的旧口径与邻帧</a><p id="count"></p><main>"""
    ]
    for row in sorted(
        rows,
        key=lambda r: (not r["added"], r["kind"] != "shot", r["group"], r["source"], r["start"]),
    ):
        group = "原四片" if row["group"] == "prior" else "另 17 片"
        kind = {"shot": "非黑场镜头", "prefix": "首帧前", "black": "黑场"}[row["kind"]]
        a = row["start"] / 1e6
        b = row["end"] / 1e6
        path = Path(row["path"])
        offset = float(Fraction(row["origin"]))
        url = (
            path.resolve().as_uri() + f"#t={max(0, offset + a - 0.75):.6f},{offset + b + 0.75:.6f}"
        )
        tags = (
            " · ".join(
                label
                for k, label in (("fixed", "固定"), ("previous", "原补漏"), ("guard", "保原镜"))
                if row["hits"][k]
            )
            or "三种均未覆盖"
        )
        if row["added"]:
            tags += " · 本次单独补入"
        page.append(
            f'<section class="{row["kind"]} {"added" if row["added"] else ""}"><b>{group} · {kind} · {row["count"]} 帧</b><small>{escape(path.name)}</small>'
        )
        if row["count"]:
            page.append(f'<img src="{row["image"]}" alt="源时钟 {row["pts"]}">')
        page.append(f'<a href="{url}">{a:.6f}–{b:.6f} 秒</a><small>{tags}</small></section>')
    page.append(
        """</main><script>function show(k){let n=0;for(const e of document.querySelectorAll('section')){e.hidden=k!=='all'&&!e.classList.contains(k);if(!e.hidden)n++}document.querySelector('#count').textContent='当前 '+n+' 段'}show('all')</script></html>"""
    )
    assert sum(r["added"] for r in rows) == 2
    s["lib"]["save"](
        root / "frames.json", dict(schemaVersion=1, source=sha(root / "score.json"), rows=rows)
    )
    (root / "index.html").write_text("".join(page), encoding="utf8")
    print(len(rows), sum(bool(r["count"]) for r in rows))


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
