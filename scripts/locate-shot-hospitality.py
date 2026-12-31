"""Probe source-shot lead-ins after retrieval. No manually specified positive frames or source times."""

import re
import runpy
import sys
from bisect import bisect_right
from pathlib import Path
from tempfile import mkdtemp

w = runpy.run_path(str(Path(__file__).with_name("retime-shot-fish.py")))
s = w["s"]

FOOD = re.compile("食物|甜品|蛋糕|点心|美食|菜肴|饭菜|餐点|餐食|面包|饮料")
OTHER = re.compile(
    "对方|另一(?:位|名|个|人)|两名|两人|二人|双人|两位|三名|多人|几名|彼此|双方|互相|各自"
)
HOLD = re.compile("托着|端着|端起|捧着|递给|送给|交给|接过|递出|接住|托盘")


def signals(hit):
    text = "。".join(hit["facts"])
    return dict(
        food=bool(FOOD.search(text)), people=bool(OTHER.search(text)), held=bool(HOLD.search(text))
    )


def expand(h, clock):
    start = h["start"]
    ts = clock["times"]
    edges = clock["edges"]
    nearest = bisect_right(edges, start) - 1
    boundary = edges[nearest] if nearest >= 0 else ts[0]
    cut = edges[nearest + 1] if nearest + 1 < len(edges) else clock["identity"]["duration"]
    # Onset candidates for further inspection. Do not infer a transfer from nearby food.
    starts = {"event": start, "center": (start + h["end"]) // 2}
    for ms in (500, 1000, 1500, 2000):
        starts[str(ms)] = max(ts[0], start - ms * 1000)
    starts["cut2s"] = boundary if 0 <= start - boundary <= 2_000_000 else start
    return dict(
        key=h["key"],
        sha=h["sha"],
        start=start,
        end=h["end"],
        flags=signals(h),
        boundary=boundary,
        nextCut=cut,
        starts={k: max(0, bisect_right(ts, v) - 1) for k, v in starts.items()},
    )


def run(root, transfer):
    data = s["read"](root / "recall.json")
    clocks = {}
    hashes = {}
    for src in data["sources"]:
        key = src["source"]
        path = transfer / (key + ".json")
        hashes[key] = s["sha"](path)
        assert hashes[key] == s["read"](transfer / "sources.json")["records"][key]
        clocks[key] = s["read"](path)
    rows = {}
    ranks = {}
    for name, hits in data["plans"].items():
        for h in hits:
            if h["key"] not in rows:
                rows[h["key"]] = expand(h, clocks[h["sha"]])
        bare = [h["key"] for h in hits]
        ranks[name] = {
            "raw": bare,
            "food": [k for k in bare if rows[k]["flags"]["food"]],
            "pair": [k for k in bare if rows[k]["flags"]["food"] and rows[k]["flags"]["people"]],
            "handoff": [k for k in bare if all(rows[k]["flags"].values())],
        }
    out = Path(mkdtemp(dir=root, prefix="lead-"))
    print(out)
    s["s"]["lib"]["save"](
        out / "lead.json",
        dict(
            schemaVersion=1,
            recall=s["sha"](root / "recall.json"),
            clocks=hashes,
            rows=rows,
            ranks=ranks,
        ),
    )
    for name in (
        "historical-E",
        "clause-E",
        "handover-E",
        "receive-E",
        "roles-E",
        "pair-E",
        "food-E",
    ):
        print(
            name, [(rows[k]["start"], rows[k]["starts"]["cut2s"]) for k in ranks[name]["handoff"]]
        )


if __name__ == "__main__":
    run(*map(Path, sys.argv[1:]))
