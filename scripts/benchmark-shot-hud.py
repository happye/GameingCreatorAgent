"""Compare the full raster and a last-known-position search on the same decoded frames."""

import runpy
import sys
from pathlib import Path
from time import perf_counter

import av
import numpy as np

t = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))
locate = t["hud"]["locate"]


def track(frame, patch, previous):
    if previous is not None:
        x, y = previous
        a, b = max(x - 48, 0), max(y - 96, 0)
        local = locate(frame[b : y + 96, a : x + 48], patch)
        if local["score"] >= 0.90:
            return dict(x=a + local["x"], y=b + local["y"], score=local["score"]), "local"
    return locate(frame, patch), "fallback" if previous else "full"


def run(frames, patch, mode):
    prev = None
    rows = []
    for im in frames:
        start = perf_counter()
        found, kind = track(im, patch, prev if mode == "tracking" else None)
        elapsed = perf_counter() - start
        prev = (found["x"], found["y"]) if found["score"] >= 0.90 else None
        rows.append(dict(**found, kind=kind, elapsed=elapsed))
    return rows


def main(folder, draft):
    loc = folder.parent
    data = t["verified"](folder / "readback.json")
    scope = t["verified"](folder / "scope.json")
    assert scope["readback"] == t["sha"](folder / "readback.json")
    mf, m = t["hud"]["evidence"](loc.parent)
    i, x, y = t["verified"](loc / "locations.json")["seed"]
    patch = t["hud"]["template"](t["hud"]["gray"](mf.parent / m["images"][i]["path"]), x, y)
    reports = []
    for key, (path, _) in t["inputs"](draft).items():
        assert data["inputs"][key] == t["sha"](path)
        cases = sorted([c for c in scope["cases"] if c["video"] == key], key=lambda c: c["start"])
        with av.open(str(path)) as src:
            reader = src.decode(video=0)
            cursor = 0
            for case in cases:
                assert cursor <= case["start"]
                while cursor < case["start"]:
                    next(reader)
                    cursor += 1
                frames = []
                while cursor < case["end"]:
                    f = next(reader)
                    assert f.pts * f.time_base * 30 == cursor
                    frames.append(t["hud"]["pixels"](f))
                    cursor += 1
                order = ["tracking", "full"] if len(reports) % 2 else ["full", "tracking"]
                by_mode = {mode: run(frames, patch, mode) for mode in order}
                prior = [r for r in data["rows"] if (r["video"], r["line"]) == (key, case["line"])]
                changed = []
                for j, (old, base, row) in enumerate(
                    zip(prior, by_mode["full"], by_mode["tracking"], strict=True)
                ):
                    assert old["score"] == base["score"] and (old["x"], old["y"]) == (
                        base["x"],
                        base["y"],
                    )
                    if (base["score"] >= 0.90) != (row["score"] >= 0.90) or (
                        base["score"] >= 0.90 and (base["x"], base["y"]) != (row["x"], row["y"])
                    ):
                        changed.append(j)
                reports.append(
                    dict(video=key, line=case["line"], changed=changed, measurements=by_mode)
                )
                print(key, case["line"], len(frames), changed, flush=True)
    for mode in ("full", "tracking"):
        times = [r["elapsed"] for case in reports for r in case["measurements"][mode]]
        print(mode, len(times), sum(times), np.median(times), np.quantile(times, 0.95))
    t["lib"]["save"](
        folder / "speed.json",
        dict(schemaVersion=1, scope=t["sha"](folder / "scope.json"), reports=reports),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
