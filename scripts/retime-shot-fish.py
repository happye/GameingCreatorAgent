"""T01 test. Warp around the spoken reward while retaining the action start and avoiding the next scene."""

import asyncio
import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

a = runpy.run_path(str(Path(__file__).with_name("align-shot-words.py")))
ocr = runpy.run_path(str(Path(__file__).with_name("check-shot-readability.py")))
s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))


def checked(path):
    assert a["digest"](path) == path.with_suffix(".json.sha256").read_text()
    return json.loads(path.read_bytes())


async def run(folder, transfer, mode="time"):
    d = checked(folder / "sync.json")
    v = d["voices"]["fish"]
    media = d["media"]["60c"]
    assert a["digest"](Path(media["sourcePath"])) == media["sha256"]
    assert a["digest"](a["JOBS"] / v["job"] / "result/narration.wav") == v["sha"]
    key = media["sha256"]
    src = s["read"](transfer / (key + ".json"))
    assert (
        s["sha"](transfer / (key + ".json")) == s["read"](transfer / "sources.json")["records"][key]
    )
    (row,) = a["layout"]("fish", v, "protect")
    pivot = row["anchor"] - row["start"]
    cut = min(t for t in src["edges"] if t > row["anchor"] * 1e6)
    span = cut / 1e6 - row["start"]
    assert row["sourceEvent"][1] < cut / 1e6
    out = Path(mkdtemp(dir=folder, prefix="retime-"))
    print(out, flush=True)
    files = []
    if mode == "time":
        arms = [
            ("fish-tail", dict(stretch=[pivot, span]), 18),
            ("fish-warp", dict(wordWarp=[pivot, span]), 18),
        ]
    else:
        assert mode == "frames"
        times = src["times"]
        first = times.index(round(row["start"] * 1e6))
        anchor = times.index(round(row["anchor"] * 1e6)) - first
        last = times.index(cut) - 1 - first
        word = round(row["word"] * 30)
        steps = [round(anchor * i / word) for i in range(word)]
        steps.extend(
            anchor + round((last - anchor) * (i - word) / (row["count"] - 1 - word))
            for i in range(word, row["count"])
        )
        arms = [
            (f"fish-fixed{q}", dict(sourceSteps=steps, first=first, crf=q), q) for q in (18, 12)
        ]
    for stem, timing, q in arms:
        files.append(await a["render_layout"](out, d["media"], v, stem, [{**row, **timing}], crf=q))
    result = dict(
        version=1,
        parent=a["digest"](folder / "sync.json"),
        sourceClock=s["sha"](transfer / (key + ".json")),
        cut=cut,
        voices={"fish": v},
        media={"60c": media},
        files=files,
    )
    path = out / "sync.json"
    path.write_text(json.dumps(result, ensure_ascii=False), encoding="utf8")
    path.with_suffix(".json.sha256").write_text(a["digest"](path), encoding="ascii")
    await ocr["main"](out, 4)


if __name__ == "__main__":
    asyncio.run(run(*map(Path, sys.argv[1:3]), *sys.argv[3:]))
