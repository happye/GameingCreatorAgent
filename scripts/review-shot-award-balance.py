"""Review all one-second before/after pairs and report raw and retained outcomes."""

import json
import os
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("review-shot-award-studio.py")))
rt = runpy.run_path(str(Path(__file__).with_name("retime-shot-award.py")))
read, sha = rt["read"], rt["sha"]


def decision(before, after):
    if not after["matches"]:
        return False
    if before["matches"] and not after["stats"]["ordered"]:
        return False
    a, b = before["stats"], after["stats"]
    return min(b["counts"]) > min(a["counts"]) and min(b["run"]) >= min(a["run"])


def collect(root, folder, extended):
    plan = read(root / "balance.json")
    base = read(root.parent / "summary.json")
    assert plan["input"] == sha(root.parent / "summary.json")
    original = root.parents[1]
    path = original / ("later.json" if extended else "cuts.json")
    meta = read(path)
    assert base["source"] == sha(path)
    data = read(folder / "readback.json")
    assert data["locations"] == sha(folder.parent / "locations.json")
    for k, t in plan["cuts"].items():
        assert data["inputs"][k] == t["sha"] == sha(root / (k + ".mp4"))
        src = original.parent if meta["cuts"][k].get("reused") else original
        assert meta["cuts"][k]["sha"] == sha(src / (k + ".mp4"))
        before = base["groups"][k]
        after = s["observation"](k, t, data, before["expected"])
        for group in (before, after):
            group["stats"] = rt["support"](group, 0)
        keep = decision(before, after)
        yield k, src, root, before, after, keep, t["shift"]


def main(*paths):
    out = Path(mkdtemp(dir=paths[0], prefix="compare-"))
    rows = {}
    inputs = []
    for i in range(0, len(paths), 2):
        root, folder = paths[i : i + 2]
        inputs.append(dict(input=sha(root / "balance.json"), result=sha(folder / "readback.json")))
        for k, src, p, before, after, keep, shift in collect(root, folder, i > 0):
            print(k, keep, before["stats"]["counts"], after["stats"]["counts"])
            assert "base" + k not in rows
            for prefix, group, where, label in [
                ("base", before, src, "原剪点"),
                ("after", after, p, f"移动 {shift:+d} 帧"),
            ]:
                url = Path(os.path.relpath(where / (k + ".mp4"), out)).as_posix()
                rows[prefix + k] = dict(
                    **group, url=url, label=label, retained=keep == (prefix == "after")
                )
    rt["r"]["lib"]["save"](
        out / "comparison.json", dict(schemaVersion=2, inputs=inputs, groups=rows)
    )
    html = (
        s["HTML"]
        .replace(
            "七条无声试片。",
            f"{len(rows) // 2} 次拾取各有两条一秒无声试片。点“原剪点”和“移动”对照，星号标出按读数保留的版本。",
        )
        .replace("v.src='../'+x.name+'.mp4'", "v.src=x.url")
        .replace(".sort((a,b)=>a.n-b.n||a.clip.startUs-b.clip.startUs)", "")
        .replace("r.n/30+' 秒 · '", "(r.retained?'★ ':'')+r.label+' · '")
        .replace("+' · 原片 '", "+' · 最长连续 '+x.stats.run.join(' / ')+' 帧 · 原片 '")
    )
    (out / "index.html").write_text(
        html.replace("DATA", json.dumps(rows, ensure_ascii=False).replace("<", r"\u003c")),
        encoding="utf8",
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
