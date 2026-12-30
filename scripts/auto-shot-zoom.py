"""T03. Lock one crop for the entire shot from previously observed icon locations."""

import asyncio
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

hud = runpy.run_path(str(Path(__file__).with_name("locate-shot-hud.py")))
z = hud["script"]("compare-shot-zoom")
read = hud["verified"]
sha = hud["sha"]


def region(p):
    # Enclose the same 1920-wide line extraction used for local OCR, rounded outwards.
    x, y = p["x"] * 2, p["y"] * 2
    return (x - 26, y - 23, x + 157, y + 28)


def decide(rows, threshold=0.9):
    found = [region(p) for p in rows if p["score"] >= threshold]
    if not found:
        return z["CASES"]["plain"]
    return z["protect"](z["CASES"]["strong"], found)


def groups(rows):
    windows = []
    for i, r in enumerate(rows):
        if r["score"] < 0.90:
            continue
        if not windows or i > windows[-1][-1] + 1:
            windows.append([])
        windows[-1].append(i)
    return windows


async def main(folder, zoom):
    locations = read(folder / "locations.json")
    meta, manifest = hud["evidence"](folder.parent)
    src = Path(manifest["media"]["sourcePath"])
    assert locations["source"] == sha(src) and locations["manifest"] == sha(meta)
    old = read(zoom / "zoom.json")
    tail = read(zoom.parent / "tail.json")
    (event,) = [e for e in tail["events"] if e["event"] == old["event"]]
    assert event["source"] == locations["source"]
    rows = locations["rows"]
    out = Path(mkdtemp(dir=folder, prefix="autozoom-"))
    print(out, flush=True)
    results = []
    for window in groups(rows):
        first = window[0]
        samples = [rows[i] for i in window]
        start = samples[0]["pts"]
        assert all(rows[i]["pts"] == manifest["images"][i]["pts"] for i in window)
        sections = [region(r) for r in samples]
        measure = [fn(box[i] for box in sections) for i, fn in enumerate([min, min, max, max])]
        chosen = decide(samples)
        entry = dict(
            first=first,
            window=window,
            seed=locations["seed"][0] in window,
            start=start,
            regions=sections,
            measure=measure,
            versions={},
        )
        for key, crop in [
            ("plain", z["CASES"]["plain"]),
            ("strong", z["CASES"]["strong"]),
            ("auto", chosen),
        ]:
            if event["frames"][0]["pts"] == start and key in old["rows"]:
                path = zoom / old["rows"][key]["file"]
                assert sha(path) == old["rows"][key]["sha"]
            else:
                r = await z["export"](
                    out,
                    dict(frames=[dict(pts=start)], path=str(src)),
                    f"{first}-{key}",
                    crop,
                    seek=max(0, int(start / 90000) - 1),
                    measure=measure,
                )
                path = out / r["file"]
            rect = z["box"](crop, measure)
            entry["versions"][key] = dict(
                file=path.resolve().relative_to(Path.cwd()).as_posix(),
                sha=sha(path),
                crop=crop,
                box=rect,
            )
        results.append(entry)
        print(first, measure, chosen, flush=True)
    hud["lib"]["save"](
        out / "trials.json",
        dict(
            schemaVersion=1,
            input=sha(folder / "locations.json"),
            zoom=sha(zoom / "zoom.json"),
            results=results,
        ),
    )


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
