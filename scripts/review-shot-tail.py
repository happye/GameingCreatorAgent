"""L01. Check saved tail-event evidence against original PTS, including nonzero starts."""

import html
import json
import runpy
import sqlite3
import sys
from contextlib import closing
from fractions import Fraction
from pathlib import Path

import av
import numpy as np

lib = runpy.run_path(str(Path(__file__).with_name("probe-shot-library.py")))
sha = lib["sha"]


def decode(src, meta, origin):
    v = src.streams.video[0]
    base = Fraction(**meta["timeBase"])
    t = base * meta["pts"]
    if int((t - origin) * 1000000) != meta["sourceUs"]:
        raise ValueError(("clock", meta, float((t - origin) * 1000000)))
    src.seek(int(t / v.time_base), stream=v)
    for frame in src.decode(v):
        if frame.pts * v.time_base == t:
            return frame.to_ndarray(width=160, height=90, format="gray")
        if frame.pts * v.time_base > t:
            break
    raise ValueError("missing PTS")


def review(path, h, d):
    root = d.parents[1]
    media = json.loads((d / "media/media-manifest.json").read_bytes())["media"]
    if media["sha256"] != h:
        raise ValueError(d)
    origin = Fraction(**media["originSeconds"])
    with closing(
        sqlite3.connect("file:" + (root / "timeline.sqlite3").as_posix() + "?mode=ro", uri=True)
    ) as db:
        event, start, end, facts = db.execute(
            """SELECT event_id,start_us,end_us,observable_facts_json FROM semantic_events
   WHERE run_id=? AND media_id=? ORDER BY end_us DESC,start_us DESC,event_id LIMIT 1""",
            (d.name, h),
        ).fetchone()
        rows = db.execute(
            """SELECT e.artifact_path,e.content_hash,e.metadata_json,e.start_us FROM evidence e
   JOIN event_evidence x USING (evidence_id,run_id,media_id) WHERE x.event_id=? AND e.kind='image' ORDER BY e.start_us""",
            (event,),
        ).fetchall()
    frames = []
    if not rows:
        raise ValueError(event)
    with av.open(str(path)) as src:
        for rel, digest, raw, us in rows:
            jpg = root / rel
            meta = json.loads(raw)
            if sha(jpg) != digest or digest != meta["sha256"] or us != meta["sourceUs"]:
                raise ValueError(rel)
            orig = decode(src, meta, origin)
            with av.open(str(jpg)) as saved:
                a, b = (
                    orig.astype(float),
                    next(saved.decode(video=0)).to_ndarray(width=160, height=90, format="gray"),
                )
            frames.append(
                dict(
                    pts=meta["pts"],
                    us=us,
                    mae=float(np.abs(a - b).mean()),
                    jpg=str(jpg),
                    sha256=digest,
                )
            )
    return dict(
        event=event,
        source=h,
        path=str(path),
        project=root.name,
        start=start,
        end=end,
        facts=json.loads(facts),
        frames=frames,
    )


def main(report):
    data = json.loads(report.read_bytes())
    if sha(report) != report.with_suffix(".sha256").read_text("ascii") or not data["finished"]:
        raise ValueError(report)
    results = []
    for asset in data["assets"]:
        path = Path(asset["path"])
        if not asset["coverage"]:
            continue
        if sha(path) != asset["source"]:
            raise ValueError(path)
        for run in sorted({c["run"] for c in asset["coverage"]}):
            for d in sorted(Path("artifacts").glob("*/runs/" + run)):
                results.append(review(path, asset["source"], d))
    page = [
        '<!doctype html><meta charset="utf-8"><title>片尾核对</title><style>body{max-width:1100px;margin:auto;background:#142231;color:white;font:18px/1.7 sans-serif}img{width:32%}a{color:#93f2da}section{border-top:1px solid #888;padding:20px 0}</style><h1>片尾核对</h1><p>每个项目取最后一条已记录事件。先点开原片核对，再展开旧描述。相同事件编号只算一次。</p>'
    ]
    for row in results:
        images = "".join(
            f'<a href="{Path(f["jpg"]).resolve().as_uri()}"><img loading="eager" alt="{f["us"] / 1e6:.3f} 秒" src="{Path(f["jpg"]).resolve().as_uri()}"></a>'
            for f in row["frames"]
        )
        page.append(
            f'<section><a href="{Path(row["path"]).resolve().as_uri()}#t={row["start"] / 1e6}">{html.escape(Path(row["path"]).name)} · {row["start"] / 1e6:.3f}–{row["end"] / 1e6:.3f} 秒</a><p>{html.escape(row["project"])}</p>{images}<details><summary>查看旧描述</summary>{html.escape(" ".join(row["facts"]))}</details></section>'
        )
        print(
            row["project"],
            row["start"],
            row["end"],
            len(row["frames"]),
            max(f["mae"] for f in row["frames"]),
        )
    (report.parent / "index.html").write_text("".join(page), encoding="utf8")
    lib["save"](report.parent / "tail.json", dict(schemaVersion=1, events=results))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
