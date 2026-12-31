"""Decode both Atom drafts and review only overlaps from distinct source files."""

import json
import os
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import quote

page = runpy.run_path(str(Path(__file__).with_name("review-shot-draft-reuse.py")))
p = page["p"]
sha, read = p["sha"], p["read"]


def main(root, traces):
    doc = read(root / "visual.json")
    assert doc["input"] == sha(root.parent / "cross.json")
    out = Path(mkdtemp(dir=root, prefix="review-"))
    print(out, flush=True)
    groups = {}
    for arm, key in [("original", "original"), ("revised", "current")]:
        path = traces / f"{arm}-atom.json"
        x = read(path)
        folder = p["folder"](traces, arm, "atom", None)
        movie = folder / "atom.mp4"
        assert sha(movie) == x["video"] and sha(folder / "drafts.json") == x["input"]
        plan = read(folder / "drafts.json")["games"]["atom"]["lines"]
        info = doc["plans"][key]
        pairs = []
        for t in info["pairs"]:
            if not t["cross"]:
                continue
            i, j = t["i"], t["j"]
            times = []
            for idx in (i, j):
                r = plan[idx - 1]
                c = r["B"]["pick"]["clip"]
                a = c["startUs"] + doc["offsets"][c["sourceSha256"]]
                assert a <= t["start"] < t["end"] <= a + c["endUs"] - c["startUs"]
                times.append(r["offset"] * 1000000 + (t["start"] - a) * 30)
            pairs.append(
                dict(
                    prev=i,
                    now=j,
                    start=t["start"],
                    end=t["end"],
                    first=times[0],
                    second=times[1],
                    lag=times[1] - times[0],
                    hint=[i, j] in x["hints"],
                )
            )
        events = p["inspect_pairs"](plan, p["px"]["frames"](movie), pairs)
        events.sort(key=lambda e: e["start"] - e["end"])
        print(
            arm,
            len(events),
            sum(e["p95"] < 6 for e in events),
            sum(e["median"] < 2 for e in events),
            max(e["median"] for e in events),
            flush=True,
        )
        groups[arm + "-atom"] = dict(
            direct=events,
            totals=info["metrics"],
            input=sha(path),
            url=quote(Path(os.path.relpath(movie, out)).as_posix()),
        )
    p["px"]["s"]["lib"]["save"](
        out / "review.json", dict(schemaVersion=1, input=sha(root / "visual.json"), groups=groups)
    )
    html = page["HTML"]
    html = (
        html[: html.index('<select id="game"')]
        + '<input type="hidden" id="game" value="atom">'
        + html[html.index('<select id="arm"') :]
    )
    html = (
        html[: html.index('<select id="basis"')]
        + '<input type="hidden" id="basis" value="direct">'
        + html[html.index('<select id="mode"') :]
    )
    html = (
        html[: html.index("“任意两句”")]
        + "同一画面在两条原片中的时差是 10.2 秒。按此对齐后，本版总重放统计所有重复出现的原片时间，每次只和上一次比较，含不足一秒的部分。下表只列不同文件之间共用至少一秒的句对，不能把时长相加。"
        + html[html.index("两边是已有诊断片") :]
    )
    html = (
        html.replace("三稿重放核对", "Atom 跨文件重放核对")
        .replace("哪段画面又出现了？", "Atom · 两条原片用到了同一段画面")
        .replace("左右各放一次相同的原片区间。", "只列来自不同文件的重放。")
        .replace("只列连续重放至少一秒的片段。", "")
    )
    html = html.replace("DATA", json.dumps(groups, ensure_ascii=False).replace("<", r"\u003c"))
    (out / "index.html").write_text(html, encoding="utf8")


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
