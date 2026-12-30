"""Check the decoded B timeline for missing footage and proximity to source witnesses."""

import runpy
import sys
from pathlib import Path

import av
import numpy as np

s = runpy.run_path("scripts/review-shot-sync.py")
f = Path(sys.argv[1])
verified = runpy.run_path("scripts/review-shot-drafts.py")["verified"]
d = verified(f / "drafts.json")
for k, data in d["games"].items():
    r = verified(f / (k + ".json"))
    assert r["input"] == s["digest"](f / "drafts.json") and r["video"] == s["digest"](
        f / (k + ".mp4")
    )
    for media in data["sources"].values():
        assert (
            runpy.run_path("scripts/probe-shot-library.py")["sha"](Path(media["sourcePath"]))
            == media["sha256"]
        )
    out = f / (k + "-frames.json")
    if out.exists():
        assert verified(out)["video"] == r["video"]
        continue
    refs = {}
    blank = []
    for i, r in enumerate(data["lines"]):
        h = r["B"]["pick"]
        if not h:
            blank.extend(range(r["offset"], r["offset"] + r["frames"]))
            continue
        m = data["sources"][h["clip"]["runId"]]
        t = h["frame"] / 1e6
        j = r["offset"] + round((t - h["clip"]["startUs"] / 1e6) * 30)
        refs[i] = [
            max(r["offset"], min(j, r["offset"] + r["frames"] - 1)),
            s["reference"](m["sourcePath"], t)[1],
        ]
    errors = {i: [] for i in refs}
    with av.open(str(f / (k + ".mp4"))) as src:
        for j, frame in enumerate(src.decode(video=0)):
            if j in blank:
                assert frame.to_ndarray(format="gray").std() < 2, (k, j)
            for i, (pos, img) in refs.items():
                r = data["lines"][i]
                if abs(pos - j) <= 3 and r["offset"] <= j < r["offset"] + r["frames"]:
                    errors[i].append((float(np.abs(s["small"](frame) - img).mean()), j - pos))
    result = {str(i + 1): min(v) for i, v in errors.items()}
    print(
        k,
        len(blank),
        len(result),
        max(result.values()),
        [i for i, v in result.items() if v[0] > 8],
        flush=True,
    )
    runpy.run_path("scripts/probe-shot-library.py")["save"](
        out,
        dict(
            schemaVersion=1, video=s["digest"](f / (k + ".mp4")), blank=len(blank), results=result
        ),
    )
