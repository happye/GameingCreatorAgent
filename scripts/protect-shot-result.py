"""Second and final repair: retain the original tail, stretch only after the cue."""

import asyncio
import json
import runpy
import sys
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("replay-shot-repair.py")))
sync = s["sync"]
audit = s["audit"]
digest = s["digest"]
read = s["read"]


def verified(path):
    assert digest(path) == path.with_suffix(".json.sha256").read_text()
    return read(path)


def protect(base, changed, anchor):
    rows = [dict(p) for p in changed]
    p = rows[2]
    pivot = anchor - p["start"]
    span = base[2]["count"] / 30
    if not 0 < pivot < span < p["count"] / 30:
        raise ValueError("No new tail to protect")
    p["stretch"] = [pivot, span]
    return rows


async def main(folder, t01):
    data = verified(folder / "repair.json")
    manifest = verified(t01 / "sync.json")
    assert digest(t01 / "sync.json") == data["timing"]
    original = data["results"]["base"]["export"]["layout"]
    changed = data["results"]["boundary"]["export"]["layout"]
    rows = protect(original, changed, data["anchor"])
    voice = manifest["voices"]["duck"]
    wav = sync["JOBS"] / voice["job"] / "result/narration.wav"
    assert digest(wav) == voice["sha"]
    words = verified(t01.parent / "duck/words.json")["result"]["words"]
    (photo,) = [x for x in words if x["text"] == "拍"]
    v = dict(
        job=voice["job"], start=0, end=read(wav.parent / "receipt.json")["audio"]["sampleCount"]
    )
    for m in manifest["media"].values():
        assert digest(Path(m["sourcePath"])) == m["sha256"]
    export = await sync["render_layout"](folder, manifest["media"], v, "protected", rows)
    trials = [data["results"][key]["export"] for key in ("base", "boundary")] + [export]
    records = []
    page = [
        """<!doctype html><meta charset=utf-8><title>S02 返工复盘</title>
<style>body{margin:2em auto;max-width:960px;padding:0 3%;background:#eef3fa;color:#143756;font:16px/1.7 system-ui}
section{background:white;padding:16px;border-radius:18px;margin:18px 0}video{width:100%}button{padding:8px;border-radius:6px;border:0;background:#186459;color:white;cursor:pointer}</style>
<h1>鸭子与拍照 · 两次返工</h1>三版同为 12.90 秒，使用原配音和同一批原片。仅比较时间，统一关闭字幕和游戏原声。正数表示画面晚于词起点。第二个锚点为拍照结果卡，不能证明快门瞬间。"""
    ]
    targets = [("鸭子", data["word"], data["anchor"]), ("拍", float(photo["start"]), 58.046444)]
    for title, item in zip(("原剪点重建", "只调边界", "保留前段，后段放慢"), trials, strict=True):
        assert digest(folder / item["name"]) == item["sha"] and item["frames"] == 387
        page.append(
            f"""<section><h2>{title}</h2><video controls preload="metadata" src="{item["name"]}"></video>"""
        )
        for term, word, anchor in targets:
            _, ref = audit["reference"](manifest["media"]["60c"]["sourcePath"], anchor)
            score = s["readback"](folder / item["name"], ref, word, item["frames"])
            records.append(dict(name=item["name"], term=term, word=word, anchor=anchor, **score))
            print(item["name"], term, score, flush=True)
            page.append(
                f"""<p><button onclick="const v=this.closest('section').querySelector('video');v.pause();v.currentTime={word}">{term} · {word:.3f} 秒</button>　最近参考帧 {score["deltaMs"]:+d} 毫秒</p>"""
            )
        page.append("</section>")
    page.append(
        "已达到两次修正上限。末镜仍回到先前时段。需独立核对慢放、动作结果和末镜语义，未改写原稿。"
    )
    (folder / "index.html").write_text("".join(page), encoding="utf8")
    out = folder / "protected.json"
    out.write_text(
        json.dumps(
            dict(
                version=1,
                parent=digest(folder / "repair.json"),
                export=export,
                measurements=records,
            ),
            ensure_ascii=False,
        ),
        encoding="utf8",
    )
    out.with_suffix(".json.sha256").write_text(digest(out), encoding="ascii")


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1]), Path(sys.argv[2])))
