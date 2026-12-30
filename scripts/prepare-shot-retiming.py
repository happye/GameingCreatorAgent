"""Prepare a new render plan with only clip timing, audio and verification anchors."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

rt = runpy.run_path(str(Path(__file__).with_name("retime-shot-repeats.py")))
s = rt["s"]
lib = s["lib"]
read = s["read"]


def main(root, merged):
    folder = root.parents[1]
    data = read(root / "handles.json")
    reps = read(root.parent / "repeat.json")
    assert data["source"] == lib["sha"](root.parent / "repeat.json")
    assert data["guard"] == lib["sha"](folder.parent / "s01-guard.json")
    assert reps["input"] == lib["sha"](folder / "drafts.json") and reps["merged"] == lib["sha"](
        merged / "drafts.json"
    )
    games = {}
    anchors = {x["line"]: x["anchor"] for x in read(merged / "drafts.json")["changes"]}
    original = read(folder / "drafts.json")["games"]
    for game, plan, video in s["inputs"](folder, merged):
        if game == "nikki":
            continue
        key = "nikki" if game == "merged" else game
        assert video == reps["rows"][game]["video"]
        result = data["results"][game]["30"]
        lines = []
        for i, r in enumerate(plan["lines"], 1):
            d = result["edits"].get(str(i), 0)
            old = original[key]["lines"][i - 1]
            assert all(old[k] == r[k] for k in ("offset", "samples", "text", "frames"))
            pick = r["B"]["pick"]
            if pick:
                if game == "merged" and i in anchors:
                    assert d == 0
                    frame = anchors[i]
                else:
                    assert pick["clip"] == old["B"]["pick"]["clip"]
                    frame = old["B"]["pick"]["frame"]
                clip = rt["move"](r, d)["B"]["pick"]["clip"]
                assert clip["startUs"] <= frame < clip["endUs"]
                pick = dict(frame=frame, clip=clip)
            lines.append(
                dict(
                    text=r["text"],
                    offset=r["offset"],
                    frames=r["frames"],
                    samples=r["samples"],
                    B=dict(pick=pick),
                )
            )
        assert s["stats"](lines) == dict(totals=result["totals"], pairs=result["pairs"])
        games[key] = dict(
            lines=lines, sources=plan["sources"], wav=plan["wav"], voiceSha=plan["voiceSha"]
        )
    out = Path(mkdtemp(dir=root, prefix="render-"))
    lib["save"](
        out / "drafts.json",
        dict(schemaVersion=1, handles=lib["sha"](root / "handles.json"), games=games),
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
