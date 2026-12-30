"""Constrain added frames by visible changes in the existing retimed diagnostic."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

px = runpy.run_path(str(Path(__file__).with_name("check-shot-retimed-pixels.py")))
s = px["s"]
rt = s["script"]("retime-shot-repeats")
read = s["read"]
sha = s["sha"]


def trim(shift, changes, limit):
    if len(changes) != abs(shift):
        raise ValueError("wrong added length")
    forward = changes if shift > 0 else changes[::-1]
    safe = next((i for i, v in enumerate(forward) if v > limit), len(forward))
    return safe if shift > 0 else -safe


def main(root):
    folder = root.parents[2]
    d = read(root / "drafts.json")
    pix = read(root / "pixels.json")
    assert pix["source"] == sha(root / "drafts.json")
    handles = read(root.parent / "handles.json")
    prior = read(root.parents[1] / "repeat.json")
    assert d["handles"] == sha(root.parent / "handles.json") and handles["source"] == sha(
        root.parents[1] / "repeat.json"
    )
    assert prior["input"] == sha(folder / "drafts.json")
    out = Path(mkdtemp(dir=root.parent, prefix="guarded-"))
    print(out, flush=True)
    games = {}
    results = {}
    for game, plan in d["games"].items():
        rec = pix["results"][game]
        if not any(c["peak"] > 28 for c in rec["checks"]):
            continue
        video = root / (game + ".mp4")
        assert sha(video) == rec["new"]
        images = px["frames"](video)
        revised = []
        old = read(folder / "drafts.json")["games"][game]
        for c in rec["checks"]:
            if c["peak"] <= 28:
                continue
            a, b, j = c["start"], c["end"], c["shift"]
            section = images[b - j - 1 : b] if j > 0 else images[a : a - j + 1]
            changes = px["deltas"](section)
            assert float(changes.max()) == c["peak"]
            k = trim(j, changes, 28)
            idx = c["line"] - 1
            r = plan["lines"][idx]
            pick = old["lines"][idx]["B"]["pick"]
            assert (
                r["B"]["pick"]["clip"]
                == rt["move"](old["lines"][idx], round(j * 1e6 / 30))["B"]["pick"]["clip"]
            )
            clip = rt["move"](old["lines"][idx], round(k * 1e6 / 30))["B"]["pick"]["clip"]
            assert clip["startUs"] <= pick["frame"] < clip["endUs"]
            r["B"]["pick"]["clip"] = clip
            revised.append(dict(line=idx + 1, before=j, after=k))
        stats = s["stats"](plan["lines"])
        print(game, revised, stats["totals"], flush=True)
        games[game] = plan
        results[game] = dict(edits=revised, **stats)
    s["lib"]["save"](
        out / "drafts.json",
        dict(schemaVersion=1, games=games, pixels=sha(root / "pixels.json"), results=results),
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
