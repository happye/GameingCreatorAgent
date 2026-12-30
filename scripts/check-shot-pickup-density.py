"""Read every output frame in two locked script rows and keep sample errors."""

import asyncio
import runpy
import sys
from pathlib import Path

t = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))
verified = t["verified"]
sha = t["sha"]
lib = t["lib"]


async def main(merged, draft):
    rep = merged.parent
    loc = rep.parent
    rec = verified(merged / "merged.json")
    d = verified(loc / "locations.json")
    mf, m = t["hud"]["evidence"](loc.parent)
    i, x, y = d["seed"]
    patch = t["hud"]["template"](t["hud"]["gray"](mf.parent / m["images"][i]["path"]), x, y)
    original = verified(draft / "drafts.json")["games"]["nikki"]
    revised = verified(merged / "drafts.json")["games"]["nikki"]
    assert (
        sha(merged / "drafts.json") == rec["input"]
        and sha(merged / "nikki.mp4") == rec["video"]
        and sha(draft / "drafts.json") == rec["original"]
    )
    inputs = {}
    for key, (path, lines) in t["inputs"](draft).items():
        if key != "draft":
            continue
        for j, (a, b) in enumerate(zip(original["lines"], revised["lines"], strict=True), 1):
            assert (
                a["text"] == b["text"] and a["frames"] == b["frames"] and a["offset"] == b["offset"]
            )
            if j not in (16, 31):
                assert (a["B"]["pick"] and a["B"]["pick"]["clip"]) == (
                    b["B"]["pick"] and b["B"]["pick"]["clip"]
                )
        selected = {
            r["offset"] + n: (r["line"], n)
            for r in lines
            if r["line"] in (16, 31)
            for n in range(r["frames"])
        }
        inputs[key] = (path, selected)
        inputs["merged"] = (merged / "nikki.mp4", selected)
    out = await t["measure"](loc, patch, inputs)
    rows = verified(out / "readback.json")["rows"]
    for key in inputs:
        for i in (16, 31):
            rr = [r for r in rows if r["video"] == key and r["line"] == i]
            print(
                key,
                i,
                len(rr),
                sum(r["name"] for r in rr),
                sum(
                    r["left"] and r["right"] and int(r["right"]) - int(r["left"]) == 1 or False
                    for r in rr
                ),
                flush=True,
            )
    lib["save"](
        out / "scope.json",
        dict(
            schemaVersion=1,
            mode="outputFrames",
            readback=sha(out / "readback.json"),
            revision=sha(merged / "merged.json"),
        ),
    )


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
