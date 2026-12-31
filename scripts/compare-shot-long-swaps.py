"""Replay real same-game S01 replacements one line at a time, no semantic credit for shorter overlaps."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("solve-shot-long-reuse.py")))
b = s["b"]
r = b["rt"]["s"]
draft = r["script"]("replay-shot-drafts")
sha, read = b["sha"], b["read"]


def measure(lines):
    totals = r["stats"](lines)["totals"]
    clips = [x["B"]["pick"]["clip"] for x in lines if x["B"]["pick"]]
    totals["longest"] = max(
        (
            min(a["endUs"], c["endUs"]) - max(a["startUs"], c["startUs"])
            for j, a in enumerate(clips)
            for c in clips[j + 1 :]
            if a["sourceSha256"] == c["sourceSha256"]
        ),
        default=0,
    )
    return totals


def compare(game, lines, items, guard, pool):
    base = measure(lines)
    records = []
    for mode in ("second", "free"):
        start = s["solve"](items, mode)["minimum"]
        for row in items:
            other = [x for x in items if x != row]
            if s["trial"](other, mode, start - 1) is not None:
                records.append(
                    dict(
                        mode=mode,
                        index=row["index"],
                        before=start,
                        without=s["solve"](other, mode)["minimum"],
                    )
                )
    options = []
    for i, line in enumerate(lines, 1):
        if not line["B"]["pick"] or (game == "nikki" and i in (16, 31)):
            continue
        choices = {}
        for mode in ("hybrid", "semantic"):
            (group,) = [
                q
                for q in guard["rows"]
                if q["query"] == line["text"]
                and q["kind"] == "draft"
                and q["game"] == game
                and q["mode"] == mode
            ]
            for h in pool[game + "-" + mode]["pool"][i - 1]:
                c = h["clip"]
                if c == line["B"]["pick"]["clip"]:
                    continue
                assert abs((c["endUs"] - c["startUs"]) * 30 - line["frames"] * 1000000) <= 30
                check = group["checks"][h["rank"] - 1]
                assert c["sourceSha256"] == check["source"] and max(
                    c["startUs"], check["start"]
                ) <= h["frame"] < min(c["endUs"], check["end"])
                key = (c["sourceSha256"], c["startUs"], c["endUs"])
                candidate = draft["rank_hit"](
                    h, check, [t["B"]["pick"] for t in lines[: i - 1] if t["B"]["pick"]], mode
                )
                if key in choices:
                    old = choices[key]
                    if (bool(old["missing"]), old["hold"], old["rank"]) <= (
                        bool(candidate["missing"]),
                        candidate["hold"],
                        candidate["rank"],
                    ):
                        continue
                choices[key] = candidate
        for candidate in choices.values():
            changed = lines.copy()
            changed[i - 1] = dict(line, B=dict(pick=candidate))
            result = measure(changed)
            review = draft["review"](line["text"], candidate, guard["legacy"])
            options.append(
                dict(
                    index=i,
                    choice=candidate,
                    review=review,
                    metrics=result,
                    stable=all(v <= base[k] for k, v in result.items()),
                    eligible=not (
                        candidate["missing"] or candidate["hold"] or review.get("accepted") is False
                    ),
                )
            )
    print(game, base["longest"], len(options), sum(t["eligible"] for t in options))
    for name, group in [
        ("all", options),
        ("screened", [x for x in options if x["eligible"]]),
        ("stable", [x for x in options if x["eligible"] and x["stable"]]),
    ]:
        wins = [x for x in group if x["metrics"]["longest"] < base["longest"]]
        print(
            name,
            len(wins),
            sorted({x["index"] for x in wins}),
            min((x["metrics"]["longest"] for x in wins), default=None),
        )
    return dict(base=base, removal=records, options=options)


def main(root, retimed, merged):
    data = read(root / "limits.json")
    guarded = root.parent
    base = guarded.parents[2]
    assert data["inputs"] == [sha(p / "drafts.json") for p in (base, merged, retimed, guarded)]
    guard = r["alloc"]["verified"]("s01-guard")
    pools = r["alloc"]["verified"]("s01-pool")
    assert pools["input"] == sha(base.parent / "s01-guard.json") == data["guard"]
    assert read(base / "drafts.json")["pool"] == sha(base.parent / "s01-pool.json")
    plans = read(retimed / "drafts.json")["games"] | read(guarded / "drafts.json")["games"]
    results = {
        key: compare(key, plan["lines"], data["results"][key]["items"], guard, pools["results"])
        for key, plan in plans.items()
    }
    out = Path(mkdtemp(dir=root, prefix="swap-"))
    r["lib"]["save"](
        out / "swaps.json", dict(schemaVersion=1, input=sha(root / "limits.json"), results=results)
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
