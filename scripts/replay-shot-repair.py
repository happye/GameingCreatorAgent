"""S02 offline. Rebuild the historical four-clip cut and test a bounded correction."""

import asyncio
import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

sync = runpy.run_path(str(Path(__file__).with_name("align-shot-words.py")))
audit = runpy.run_path(str(Path(__file__).with_name("review-shot-sync.py")))
read = sync["read"]
digest = sync["digest"]
jobs = sync["JOBS"]
EXPORT = "80c7b55c02fd4b8785513766b0f4b62c"
REVISION = "c3a4fa7555dd405893c646723a713b77"


def trim(rows, cut):
    adjusted = [dict(row) for row in rows]
    delta = rows[2]["offset"] - cut
    adjusted[1]["count"] -= delta
    adjusted[2]["count"] += delta
    adjusted[2]["offset"] = cut
    if min(r["count"] for r in adjusted) <= 0:
        raise ValueError("empty clip")
    return adjusted


def overlap(rows):
    for i, r in enumerate(rows):
        for s in rows[:i]:
            if (
                r["run"] == s["run"]
                and min(r["start"] + r["count"] / 30, s["start"] + s["count"] / 30)
                - max(r["start"], s["start"])
                > 1e-6
            ):
                return True
    return False


def signed_distance(rows, run, anchor, word):
    times = [
        r["offset"] / 30 + anchor - r["start"]
        for r in rows
        if r["run"] == run and r["start"] <= anchor < r["start"] + r["count"] / 30
    ]
    return min(times, key=lambda t: abs(t - word)) - word if times else None


def candidate(row, word, event):
    # Centre the observed action on the requested output word without changing length.
    anchor = (event["startUs"] + event["endUs"]) / 2e6
    return dict(row, run=event["eventId"][:3], start=anchor - (word - row["offset"] / 30))


def readback(path, reference, start, count):
    with av.open(str(path)) as video:
        frames = [audit["small"](f) for f in video.decode(video=0)]
    assert len(frames) == count
    errors = [float(np.abs(x - reference).mean()) for x in frames]
    i = int(np.argmin(errors))
    return dict(frame=i, deltaMs=round((i / 30 - start) * 1000), mae=errors[i])


async def main(t01):
    study = t01 / "sync.json"
    assert digest(study) == study.with_suffix(".json.sha256").read_text()
    obj = read(study)
    folder = Path(mkdtemp(prefix="s02-", dir=t01.parent.parent))
    print(folder, flush=True)
    prev = jobs / EXPORT / "result"
    revision = jobs / REVISION / "result"
    original = read(prev / "receipt.json")
    assert original["files"]["video.mp4"] == digest(prev / "video.mp4")
    assert read(revision / "receipt.json")["files"]["edit-decision.json"] == digest(
        revision / "edit-decision.json"
    )
    assert read(prev.parent / "request.json")["request"]["revisionJobId"] == REVISION
    edl = read(revision / "edit-decision.json")
    assert edl["fpsNumerator"] == 30 and edl["fpsDenominator"] == 1
    v = obj["voices"]["duck"]
    assert original["narration"]["selection"]["assetJobId"] == v["job"]
    root = jobs / v["job"] / "result"
    assert digest(root / "narration.wav") == v["sha"] == original["narration"]["wavSha256"]
    voice = dict(job=v["job"], start=0, end=read(root / "receipt.json")["audio"]["sampleCount"])
    word = v["start"] / 22050 + v["words"]["鸭子"]
    rows = []
    for s in edl["segments"]:
        run = s["runId"][:3]
        assert s["sourceSha256"] == obj["media"][run]["sha256"] == digest(Path(s["sourcePath"]))
        assert s["transitionIn"]["type"] == "cut" and s["speed"] == dict(numerator=1, denominator=1)
        rows.append(
            dict(
                run=run,
                start=s["startUs"] / 1e6,
                count=s["outputFrames"],
                offset=s["outputStartFrame"],
            )
        )
    assert len(rows) == 4 and not overlap(rows)
    saved = t01.parent.parent.parent / "heart1217"
    review = read(saved / "check-search.json")
    search = read(saved / "search.json")
    assert (
        review["searchId"] == search["searchId"]
        and review["sourceSha256"] == obj["media"]["60c"]["sha256"]
    )
    anchor = max(f["sourceUs"] for f in review["frames"] if f["id"] in review["frameIds"]) / 1e6
    assert review["verdict"] == "support"
    cut = round(30 * (word - (anchor - rows[2]["start"])))
    changed = trim(rows, cut)
    assert not overlap(changed)
    # Keep the original neighbours locked when considering a replacement.
    proposals = []
    for event in search["candidates"]:
        visible = " ".join(event["observableFacts"])
        trial = [dict(r) for r in rows]
        trial[1] = candidate(trial[1], word, event)
        blocked = (
            "缺鸭子证据" if "鸭" not in visible else "与其他镜头重叠" if overlap(trial) else None
        )
        proposals.append(dict(rank=event["rank"], reason=blocked, layout=trial))
    options = {"base": rows, "boundary": changed}
    replacement = next((x for x in proposals if not x["reason"]), None)
    if replacement:
        options["replace"] = replacement["layout"]
    _, reference = audit["reference"](obj["media"]["60c"]["sourcePath"], anchor)
    results = {}
    for name, layout in options.items():
        assert sum(x["count"] for x in layout) == original["frames"]
        export = await sync["render_layout"](folder, obj["media"], voice, name, layout)
        measured = readback(folder / export["name"], reference, word, original["frames"])
        results[name] = dict(
            export=export, measured=measured, expected=signed_distance(layout, "60c", anchor, word)
        )
        print(name, measured, flush=True)
    print("proposals", [p["reason"] for p in proposals])
    out = folder / "repair.json"
    out.write_text(
        json.dumps(
            dict(
                version=1,
                original=digest(prev / "video.mp4"),
                edit=digest(revision / "edit-decision.json"),
                timing=digest(study),
                word=word,
                anchor=anchor,
                results=results,
                proposals=proposals,
            ),
            ensure_ascii=False,
        ),
        encoding="utf8",
    )
    out.with_suffix(".json.sha256").write_text(digest(out), encoding="ascii")


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
