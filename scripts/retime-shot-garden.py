"""T01 local cross-source allocation. Keep both action windows and an exact source-frame map."""

import asyncio
import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

w = runpy.run_path(str(Path(__file__).with_name("retime-shot-fish.py")))
a = w["a"]
s = w["s"]


def positions(n, last):
    assert 0 < n <= last
    return [round(j * last / n) for j in range(n + 1)]


def allocate(voice, clocks, delay):
    garden, cook = a["layout"]("garden", voice, "protect")
    size = garden["count"] + cook["count"]
    first = round(garden["word"] * 30)
    second = round(cook["word"] * 30) + delay
    # Include both bounding frames, so one output interval is the cut itself.
    cut = min(range(first + 2, second), key=lambda c: max(30 / (c - 1 - first), 30 / (second - c)))
    for p, count, offset, word in [(garden, cut, 0, first), (cook, size - cut, cut, second)]:
        ts = clocks[p["run"]]
        start = ts.index(round(p["sourceEvent"][0] * 1e6))
        mid = ts.index(round(p["anchor"] * 1e6))
        stop = ts.index(round(p["sourceEvent"][1] * 1e6) - 1)
        head = positions(word - offset, mid - start)
        if offset == 0:
            tail = positions(count - len(head), stop - mid)
        else:
            tail = list(range(count - len(head) + 1))
        steps = head + [mid - start + x for x in tail[1:]]
        assert steps[-1] >= stop - start and len(steps) == count
        p.update(
            start=ts[start] / 1e6,
            first=start,
            count=count,
            offset=offset,
            sourceSteps=steps,
            inputSpan=(ts[start + steps[-1]] - ts[start]) / 1e6,
            marker=word,
            protected=[start, stop],
        )
    return [garden, cook]


def serve(voice, clocks, retime):
    garden, cook = allocate(voice, clocks, 0)
    start, contact, received = [
        round(voice["words"][term] * 30) for term in ("美食", "招待", "好友")
    ]
    n = cook["count"] + cook["offset"] - start
    cook["count"] = start - cook["offset"]
    cook["sourceSteps"] = cook["sourceSteps"][: cook["count"]]
    assert cook["first"] + cook["sourceSteps"][-1] >= cook["protected"][1]
    first = 5367
    times = clocks["60c"]
    steps = [2 * j for j in range(n)]
    if retime:
        steps = positions(contact - start, 5382 - first)
        steps.extend(5382 - first + j for j in positions(received - contact, 5400 - 5382)[1:])
        steps.extend(5400 - first + 2 * j for j in range(1, n - (received - start)))
    assert len(steps) == n
    handoff = dict(
        run="60c",
        term="招待",
        word=voice["words"]["招待"],
        offset=start,
        count=n,
        start=times[first] / 1e6,
        first=first,
        sourceSteps=steps,
        sourceEvent=[times[first] / 1e6, (times[5400] + 1) / 1e6],
        anchor=times[5382] / 1e6,
        protected=[first, 5400],
        marker=contact,
        inputSpan=(times[first + steps[-1]] - times[first]) / 1e6,
    )
    return [garden, cook, handoff]


async def run(folder, transfer, mode="gap"):
    d = w["checked"](folder / "sync.json")
    v = d["voices"]["garden"]
    assert a["digest"](a["JOBS"] / v["job"] / "result/narration.wav") == v["sha"]
    clocks = {}
    sources = {}
    for name, media in d["media"].items():
        key = media["sha256"]
        assert s["sha"](Path(media["sourcePath"])) == key
        p = transfer / (key + ".json")
        sources[name] = s["sha"](p)
        assert sources[name] == s["read"](transfer / "sources.json")["records"][key]
        clocks[name] = s["read"](p)["times"]
    out = Path(mkdtemp(dir=folder, prefix="garden-"))
    print(out, flush=True)
    files = []
    assert mode in ("gap", "serve")
    for delay in (0, 6) if mode == "gap" else (0, 1):
        plan = allocate(v, clocks, delay) if mode == "gap" else serve(v, clocks, delay)
        print([(p["count"], p["marker"], p["protected"]) for p in plan])
        files.append(await a["render_layout"](out, d["media"], v, f"garden-{mode}{delay}", plan))
    result = dict(
        version=1,
        parent=a["digest"](folder / "sync.json"),
        clocks=sources,
        voices={"garden": v},
        media=d["media"],
        files=files,
    )
    path = out / "sync.json"
    path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf8")
    path.with_suffix(".json.sha256").write_text(a["digest"](path), encoding="ascii")


if __name__ == "__main__":
    asyncio.run(run(*map(Path, sys.argv[1:3]), *sys.argv[3:]))
