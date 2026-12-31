"""Compare browser duplicate hints with exact planned frame reuse in seven mapped cuts."""

import runpy
import sys
from collections import Counter
from itertools import groupby
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

w = runpy.run_path(str(Path(__file__).with_name("retime-shot-fish.py")))
s = w["s"]


def run(browser, *roots):
    doc = s["read"](browser / "browser.json")
    rows = doc["rows"]
    files = {}
    arrays = {}
    for root in roots:
        p = root / ("trial.json" if (root / "trial.json").is_file() else "sync.json")
        assert doc["sources"][root.name] == s["sha"](p)
        d = s["read"](p) if p.name == "trial.json" else w["checked"](p)
        for f in d["files"]:
            path = root / f["name"]
            assert s["sha"](path) == f["sha"]
            item = next(r for r in rows if r["url"] == "/" + path.name)
            assert item["choice"]["clip"]["sourceSha256"] == f["sha"]
            frames = [
                (seg["run"], seg["first"] + step)
                for seg in f["layout"]
                for step in seg["sourceSteps"]
            ]
            assert len(frames) == 157
            files[path.name] = frames
            with av.open(str(path)) as c:
                arrays[path.name] = np.stack(
                    [x.to_ndarray(width=160, height=90, format="gray") for x in c.decode(video=0)]
                ).astype(np.int16)
    result = []
    for i, j, hint in doc["result"]["pairs"]:
        a, b = [rows[n]["url"][1:] for n in (i, j)]
        if a not in files or b not in files:
            continue
        same = [x == y for x, y in zip(files[a], files[b], strict=True)]
        total = sum((Counter(files[a]) & Counter(files[b])).values())
        longest = max((len(list(g)) for k, g in groupby(same) if k), default=0)
        prefix = next((k for k, v in enumerate(same) if not v), len(same))
        diff = np.abs(arrays[a] - arrays[b]).mean(axis=(1, 2))
        entry = dict(
            a=a,
            b=b,
            hint=hint,
            shared=total,
            aligned=sum(same),
            longest=longest,
            prefix=prefix,
            commonTail=sum(same[-37:]),
            prefixMAE=float(diff[:120].mean()),
            tailMAE=float(diff[-37:].mean()),
        )
        result.append(entry)
        if hint or prefix >= 120:
            print(
                i,
                j,
                "hint" if hint else "-",
                total,
                prefix,
                sum(same[-37:]),
                round(entry["prefixMAE"], 2),
                round(entry["tailMAE"], 2),
            )
    assert len(result) == 21
    out = Path(mkdtemp(dir=browser, prefix="overlap-"))
    s["s"]["lib"]["save"](
        out / "overlap.json",
        dict(schemaVersion=1, parent=s["sha"](browser / "browser.json"), pairs=result),
    )
    print(out)


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
