"""V02. Evaluate previously saved sampling schedules on separate footage regions."""

import runpy
import sys
from html import escape
from pathlib import Path
from tempfile import mkdtemp

c = runpy.run_path(str(Path(__file__).with_name("compare-shot-events.py")))
s = c["s"]
read, sha = s["read"], s["sha"]


def run(root, phases):
    late = read(root / "cores.json")["records"]
    first = read(phases.parent.parent / "cores.json")["records"]
    grid = read(phases / "phases.json")
    arms = read(phases.parent / "scores.json")
    assert grid["parent"] == sha(phases.parent / "scores.json") and arms["cores"] == sha(
        phases.parent.parent / "cores.json"
    )
    out = Path(mkdtemp(dir=root, prefix="replay-"))
    stats = {}
    html = [
        '<meta charset="utf-8"><title>后段短事件取图复查</title><style>body{margin:auto;max-width:1120px;font:17px system-ui;background:#111925;color:#eff5ff}header{position:sticky;top:0;background:#254160;padding:12px}b{color:#66efbb}span{color:#ffae8b}</style><h1>三款游戏后段取图复查</h1><header>前一帧　｜　核心起点　｜　中间　｜　核心末帧　｜　后一帧　　　时间按原片计算，取到画面仍需确认能否读懂。</header>'
    ]
    for k, rows in late.items():
        assert max(x["end"] for x in first[k]) <= min(x["start"] for x in rows)
        ts = read(root.parent / (k + ".json"))["times"]
        assert [(x["start"], x["end"], x["label"]) for x in rows] == [
            (ts[a], ts[b + 1], label) for a, b, label in c["f"]["LATE"][k]
        ]
        g = stats[k] = {m: c["hits"](v["times"], rows) for m, v in arms["records"][k].items()}
        for m, variants in grid["records"][k].items():
            for v in variants:
                g[m + str(v["offsetMs"])] = c["hits"](v["times"], rows)
        for i, x in enumerate(rows):
            assert sha(root / x["image"]) == x["sha256"]
            flags = []
            for m, label in [
                ("fixed", "固定"),
                ("motionGuard", "运动"),
                ("pulseGuard", "色差"),
                ("addPulse", "固定加色差"),
                ("addMotion", "固定加运动"),
            ]:
                flags.append(f"<b>{label} ✓</b>" if i in g[m] else f"<span>{label} ×</span>")
            html.append(
                f'<p>{k[:6]} · {escape(x["label"])} · {x["start"] / 1e6:.3f} 秒起 · {(x["end"] - x["start"]) / 1000:.1f} 毫秒</p><img width="100%" src="../{x["image"]}"><div>{"　".join(flags)}</div>'
            )
    for m in g:
        hits = [len(z[m]) for z in stats.values()]
        print(m, hits, sum(hits), sum(len(set(z["fixed"]) - set(z[m])) for z in stats.values()))
    s["s"]["lib"]["save"](
        out / "result.json",
        dict(
            schemaVersion=1,
            phases=sha(phases / "phases.json"),
            cores=sha(root / "cores.json"),
            records=stats,
        ),
    )
    (out / "index.html").write_text("".join(html), encoding="utf8")
    print(out)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
