"""Compare actual frame locations across T03 cuts and simulate edge loss on L01 evidence."""

import json
import runpy
import sys
from pathlib import Path

import av
import numpy as np

sync = runpy.run_path(str(Path(__file__).with_name("review-shot-sync.py")))
digest = sync["digest"]


def anchor(layout, t):
    matches = [
        r for r in layout if r["run"] == "60c" and r["start"] <= t < r["start"] + r["count"] / 30
    ]
    if len(matches) != 1:
        raise ValueError("missing or repeated anchor")
    r = matches[0]
    return round(r["offset"] + (t - r["start"]) * 30)


def locate(path, index, target):
    with av.open(str(path)) as src:
        v = src.streams.video[0]
        src.seek(int((index - 4) / 30 / v.time_base), stream=v)
        errors = []
        for frame in src.decode(v):
            pos = round(frame.pts * v.time_base * 30)
            if pos > index + 4:
                break
            if pos >= index - 4:
                errors.append((float(np.abs(sync["small"](frame) - target).mean()), pos))
        error, closest = min(errors, key=lambda pair: (pair[0], abs(pair[1] - index)))
        return dict(expected=index, nearest=closest, mae=round(error, 3))


def main(folder, library):
    path = folder / "rhythm.json"
    assert digest(path) == path.with_suffix(".json.sha256").read_text()
    study = json.loads(path.read_bytes())
    project = Path("artifacts/心动小镇-下班以后-1217")
    m = json.loads(next(project.glob("runs/60c*/media/media-manifest.json")).read_bytes())["media"]
    assert digest(Path(m["sourcePath"])) == m["sha256"]
    anchors = {
        t: sync["reference"](m["sourcePath"], t)[1] for t in [51.046444, 56.046444, 58.046444]
    }
    results = {}
    for exp in study["exports"][:4]:
        path = folder / exp["file"]
        assert digest(path) == exp["sha"]
        layout = study["variants"]["straight" if path.stem == "direct" else "locked"]["video"][
            "layout"
        ]
        results[path.stem] = [
            locate(path, anchor(layout, t), target) for t, target in anchors.items()
        ]
    print(results)
    tail = library / "tail.json"
    assert digest(tail) == tail.with_suffix(".sha256").read_text()
    event = next(
        e
        for e in json.loads(tail.read_bytes())["events"]
        if e["start"] == 56046444 and "无限暖暖" in e["path"]
    )
    rows = []
    for f in event["frames"]:
        jpg = Path(f["jpg"])
        assert digest(jpg) == f["sha256"]
        with av.open(str(jpg)) as con:
            gray = next(con.decode(video=0)).to_ndarray(width=1280, height=720, format="gray")
        roi = gray[516:556, 28:172]
        rows.append(
            dict(
                us=f["us"],
                peak=int(roi.max()),
                brightPixels=int((roi > 180).sum()),
                leftPixels=int((roi[:, :4] > 180).sum()),
            )
        )
    print(rows)
    out = folder / "readback.json"
    out.write_text(
        json.dumps(dict(schemaVersion=1, targets=list(anchors), frames=results, edgeProbe=rows)),
        encoding="utf8",
    )
    out.with_suffix(".sha256").write_text(digest(out))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
