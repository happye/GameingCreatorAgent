"""V01 offline review of the existing 4 x 45 frames. No model requests."""

import asyncio
import hashlib
import json
import re
from collections import defaultdict
from html import escape
from pathlib import Path

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

ROOT = Path(".cache/scratch/shot95")


def groups(size):
    files = sorted((ROOT / "deepseek-groups").glob(f"g{size}-*.events.json"))
    if len(files) != 180 // size:
        raise ValueError("Missing study files")
    result = defaultdict(list)
    for file in files:
        _, run, start = file.name.split(".")[0].split("-")
        for event in json.loads(file.read_bytes()):
            ids = event["evidence_ids"]
            for key in ids:
                if not key.startswith(run) or not 0 <= int(key.split(":")[-1]) - int(start) < size:
                    raise ValueError(file)
                result[key].append((ids, " ".join(event["observable_facts"])))
    return result


def numbers(text):
    return set(re.findall(r"(?<![\d.])\d{2,}(?:\.\d+)?(?![\d.])", text))


def main():
    sides = [groups(n) for n in (5, 9)]
    keys = sorted(sides[0])
    if set(keys) != set(sides[1]) or len(keys) != 180:
        raise ValueError("Unpaired frames")
    cuts = json.loads((ROOT.parent / "observations/cuts.json").read_bytes())
    frames = {}
    for run in {key[:7] for key in keys}:
        mf = Path(cuts[run]["manifest"])
        for frame in json.loads(mf.read_bytes())["images"][:45]:
            path = mf.parent / frame["path"]
            if hashlib.sha256(path.read_bytes()).hexdigest() != frame["sha256"]:
                raise ValueError(path)
            frames[frame["evidenceId"]] = (path, frame["sourceUs"])
    batch = asyncio.run(
        WindowsOcrEngine(ROOT).recognize(
            [frames[k][0] for k in keys], ("en-US", "zh-Hans-CN"), CancellationContext("v01", 600)
        )
    )
    if batch.failed or len(batch.readings) != 2 * len(keys):
        raise ValueError("Incomplete OCR coverage")
    ocr = defaultdict(set)
    for reading in batch.readings:
        for line in reading.lines:
            ocr[reading.index].update(numbers(line.text))
    print("OCR", batch.available_languages, len(batch.readings), "failed", len(batch.failed))
    body = []
    counts = [0, 0, 0, 0]
    for i, key in enumerate(keys):
        path, us = frames[key]
        entries = [s[key] for s in sides]
        standalone = [any(len(ids) == 1 for ids, _ in group) for group in entries]
        diff = standalone[0] != standalone[1]
        descriptions = [" / ".join(t for _, t in group) for group in entries]
        shared = [numbers(t) & ocr[i] for t in descriptions]
        if diff:
            counts[standalone.index(True)] += 1
        for n, common in enumerate(shared):
            counts[n + 2] += bool(common)
        label = f"{key[:7]} · {i % 45:02} · {us / 1e6:.3f} s"
        if shared[0] != shared[1]:
            print(label, shared)
        body.append(
            f'<article class="{"diff" if diff else ""}"><h2>{label}</h2>'
            f'<img loading="lazy" src="{escape(path.resolve().as_uri())}" alt="{label}">'
            f"<details><summary>查看两组描述和本机数字线索</summary>"
            f"<p>5 张 · {escape(descriptions[0])}</p><p>9 张 · {escape(descriptions[1])}</p>"
            f"<p>OCR · {escape(' '.join(sorted(ocr[i]))) or '无可比数字'}</p></details></article>"
        )
    print("Only standalone 5/9, frames sharing any OCR number 5/9", counts)
    page = """<!doctype html><html lang="zh"><meta charset="utf-8"><title>V01 分组核对</title>
<style>body{max-width:960px;margin:auto;background:#122433;color:white;font:17px/1.65 system-ui}
header{position:sticky;top:0;background:#122433;padding:12px}img{max-width:100%}
article{background:#203748;padding:16px;margin:16px;border-radius:12px}summary{cursor:pointer}
.diff h2{color:#ffd581}body.only article:not(.diff){display:none}</style>
<header>V01 · 先看画面，再展开描述。数字重合不能证明归属。
<label><input type="checkbox" onchange="document.body.classList.toggle('only',this.checked)">
只看单帧分歧</label></header>"""
    (ROOT / "V01.html").write_text(page + "".join(body) + "</html>", encoding="utf8")


if __name__ == "__main__":
    main()
