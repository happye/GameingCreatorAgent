"""Compare before and after clips from the same pickup event without combining OCR across exports."""

import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("review-shot-award-studio.py")))
rt = runpy.run_path(str(Path(__file__).with_name("retime-shot-award.py")))
read, sha = s["read"], s["sha"]


def main(root, folder):
    plan = read(root / "balance.json")
    base = read(root.parent / "summary.json")
    assert plan["input"] == sha(root.parent / "summary.json")
    original = root.parents[1]
    meta = read(original / "cuts.json")
    assert base["source"] == sha(original / "cuts.json")
    data = read(folder / "readback.json")
    assert data["locations"] == sha(folder.parent / "locations.json")
    rows = {}
    for k, t in plan["cuts"].items():
        assert data["inputs"][k] == t["sha"] == sha(root / (k + ".mp4"))
        assert meta["cuts"][k]["sha"] == sha(original / (k + ".mp4"))
        before = base["groups"][k]
        observations = [
            dict(x, us=round(x["frame"] * 1e6 / 30)) for x in data["rows"] if x["video"] == k
        ]
        assert [x["frame"] for x in observations] == list(range(before["n"]))
        after = dict(
            name=k,
            expected=before["expected"],
            n=30,
            clip=t["clip"],
            names=[x["frame"] for x in observations if x["name"]],
            numbers=[
                x["frame"]
                for x in observations
                if x["left"]
                and x["right"]
                and before["expected"].endswith(f"从{x['left']}变成{x['right']}")
            ],
            matches=[
                (a, b)
                for a, b, left, right in s["s"]["pairs"](observations)
                if before["expected"].endswith(f"从{left}变成{right}")
            ],
        )
        for prefix, group, url, label in [
            ("base", before, "../../../", "原剪点"),
            ("after", after, "../", f"移动 {t['shift']:+d} 帧"),
        ]:
            stat = rt["support"](group, 0)
            print(k, prefix, stat)
            rows[prefix + k] = dict(**group, url=url + k + ".mp4", label=label, stats=stat)
    out = Path(mkdtemp(dir=root, prefix="compare-"))
    s["s"]["s"]["s"]["lib"]["save"](
        out / "comparison.json",
        dict(
            schemaVersion=1,
            input=sha(root / "balance.json"),
            result=sha(folder / "readback.json"),
            groups=rows,
        ),
    )
    html = (
        s["HTML"]
        .replace("七条无声试片。", "两次拾取，各有原剪点和移动后的无声片段，时长均为一秒。")
        .replace("v.src='../'+x.name+'.mp4'", "v.src=x.url")
        .replace(".sort((a,b)=>a.n-b.n||a.clip.startUs-b.clip.startUs)", "")
        .replace("r.n/30+' 秒 · '", "r.label+' · '")
        .replace("+' · 原片 '", "+' · 最长连续 '+x.stats.run.join(' / ')+' 帧 · 原片 '")
    )
    (out / "index.html").write_text(
        html.replace("DATA", json.dumps(rows, ensure_ascii=False).replace("<", r"\u003c")),
        encoding="utf8",
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
