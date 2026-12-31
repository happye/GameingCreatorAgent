"""Create a dinner interaction candidate from ranked evidence, not a hand-authored frame list."""

import asyncio
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

g = runpy.run_path(str(Path(__file__).with_name("retime-shot-garden.py")))
s = g["s"]
w = g["w"]
a = g["a"]


def place(row, voice, clocks, media, slow):
    (run,) = [run for run, m in media.items() if m["sha256"] == row["sha"]]
    ts = clocks[run]
    first = row["starts"]["cut2s"]
    start = round(voice["words"]["美食"] * 30)
    word = round(voice["words"]["招待"] * 30)
    total = ((voice["end"] - voice["start"]) * 30 + 22049) // 22050
    count = total - start
    fps = round(1e6 / (ts[first + 1] - ts[first]))
    # Use the native samples if available. Half speed only up to the spoken action.
    ratio = fps / 30
    assert ratio >= 1
    prefix = word - start if slow and ratio >= 2 else 0
    steps = [round(ratio * (min(j, prefix) / 2 + max(0, j - prefix))) for j in range(count)]
    assert ts[first + steps[-1]] < row["nextCut"]
    return dict(
        run=run,
        term="招待",
        start=ts[first] / 1e6,
        offset=start,
        count=count,
        word=voice["words"]["招待"],
        first=first,
        sourceSteps=steps,
        inputSpan=(ts[first + steps[-1]] - ts[first]) / 1e6,
        event=row["key"],
        prefix=prefix,
    )


async def render(lead, transfer):
    d = s["read"](lead / "lead.json")
    assert d["recall"] == s["sha"](lead.parent / "recall.json")
    recall = s["read"](lead.parent / "recall.json")
    parent = lead.parent.parent / "sync.json"
    assert s["sha"](parent) == recall["voice"]
    original = w["checked"](parent)
    v = original["voices"]["garden"]
    assert v["text"].strip() == recall["queries"]["script"]
    assert s["sha"](a["JOBS"] / v["job"] / "result/narration.wav") == v["sha"]
    times = {}
    for run, meta in original["media"].items():
        key = meta["sha256"]
        p = transfer / (key + ".json")
        assert s["sha"](p) == d["clocks"][key] and s["sha"](Path(meta["sourcePath"])) == key
        times[run] = s["read"](p)["times"]
    out = Path(mkdtemp(dir=lead, prefix="trial-"))
    print(out, flush=True)
    trials = []
    for arm, slow in (("raw", False), ("handoff", False), ("handoff", True)):
        ranking = d["ranks"]["script-E"][arm]
        if not ranking:
            continue
        row = d["rows"][ranking[0]]
        tail = place(row, v, times, original["media"], slow)
        first, middle = g["allocate"](v, times, 0)
        middle["count"] = tail["offset"] - middle["offset"]
        middle["sourceSteps"] = middle["sourceSteps"][: middle["count"]]
        plan = [first, middle, tail]
        stem = f"script-{arm}-{int(slow)}"
        result = await a["render_layout"](out, original["media"], v, stem, plan)
        print(stem, tail["run"], tail["first"], tail["sourceSteps"][-1], flush=True)
        trials.append(result)
    s["s"]["lib"]["save"](
        out / "trial.json",
        dict(
            schemaVersion=1,
            parent=s["sha"](lead / "lead.json"),
            query=recall["queries"]["script"],
            voice=v["sha"],
            files=trials,
        ),
    )


if __name__ == "__main__":
    asyncio.run(render(*map(Path, sys.argv[1:])))
