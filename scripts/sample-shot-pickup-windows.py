"""Frame census for same-footage resampling. Cases chosen before dense OCR, not a blind set."""

import asyncio
import runpy
import sys
from pathlib import Path

t = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))
verified = t["verified"]
sha = t["sha"]
# One diagnostic copy per distinct pickup, three additional historical cuts.
# Negatives are cut-truncated selections, not unrelated games.
CASES = {
    "draft": {2: 29, 3: 76, 7: 56, 14: 11, 15: 112, 1: 113, 13: 29, 24: 59},
    "history": {5: 112, 15: 76, 16: 56, 31: 29},
}
TRUNCATED = {("draft", 1), ("draft", 13), ("draft", 24), ("history", 31)}


def window(line, center):
    n = min(75, line["frames"])
    start = min(max(line["offset"], center - 12), line["offset"] + line["frames"] - n)
    return range(start, start + n)


async def main(loc, draft):
    d = verified(loc / "locations.json")
    mf, m = t["hud"]["evidence"](loc.parent)
    i, x, y = d["seed"]
    patch = t["hud"]["template"](t["hud"]["gray"](mf.parent / m["images"][i]["path"]), x, y)
    inputs = {}
    cases = []
    for key, (path, lines) in t["inputs"](draft).items():
        frames = {}
        mapping = t["mapping"](lines, d["source"], d["rows"])
        for n, seed in CASES[key].items():
            row = lines[n - 1]
            (center,) = [j for j, ref in mapping.items() if ref == (n, seed)]
            span = window(row, center)
            frames.update({frame: (n, frame - span.start) for frame in span})
            cases.append(
                dict(
                    video=key,
                    line=n,
                    anchor=seed,
                    start=span.start,
                    end=span.stop,
                    source=row["clip"]["startUs"],
                    complete=(key, n) not in TRUNCATED,
                )
            )
        inputs[key] = (path, frames)
    out = await t["measure"](loc, patch, inputs)
    t["lib"]["save"](
        out / "scope.json", dict(schemaVersion=1, readback=sha(out / "readback.json"), cases=cases)
    )


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
