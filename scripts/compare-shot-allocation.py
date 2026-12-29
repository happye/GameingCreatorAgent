"""T02. Same decoded candidate pool and same row lengths in all arms."""

import hashlib
import json
from collections import defaultdict
from pathlib import Path

W = Path(".cache/scratch/shot95")


def allocated(picks):
    """Union of covered source time, independently per source."""
    spans = defaultdict(list)
    for hit in picks:
        if hit is not None:
            c = hit["clip"]
            spans[c["sourceSha256"]].append((c["startUs"], c["endUs"]))
    total = 0
    for intervals in spans.values():
        end = 0
        for a, b in sorted(intervals):
            total += max(0, b - max(a, end))
            end = max(end, b)
    return total


def duration(h):
    return h["clip"]["endUs"] - h["clip"]["startUs"] if h else 0


def arrange(pool, scarce=False, penalty=False, strict=False):
    order = list(range(len(pool)))
    if scarce:
        order.sort(key=lambda i: len(pool[i]))
    picks = [None] * len(pool)
    for i in order:
        before = allocated(picks)
        rated = []
        for h in pool[i]:
            repeated = duration(h) + before - allocated([*picks, h])
            if strict and repeated:
                continue
            # Reserve unique material before accepting any repeated span.
            rated.append((repeated if penalty else int(repeated > 0), h["rank"], h))
        if rated:
            picks[i] = min(rated, key=lambda x: x[:2])[2]
    return picks


def summarize(picks):
    present = [x for x in picks if x]
    return dict(
        filled=len(present),
        first=sum(x["rank"] == 1 for x in present),
        seconds=sum(map(duration, picks)) / 1e6,
        reused=(sum(map(duration, picks)) - allocated(picks)) / 1e6,
    )


def verified(name):
    p = W / (name + ".json")
    raw = p.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == p.with_suffix(".json.sha256").read_text()
    return json.loads(raw)


def protect(pool, baseline):
    """Only accept a globally shorter repeated span with no worse retrieval rank."""
    picks = list(baseline)
    while True:
        gain = 0
        before = allocated(picks)
        for i, options in enumerate(pool):
            for option in options:
                if option["rank"] >= picks[i]["rank"]:
                    continue
                increase = allocated([*picks[:i], option, *picks[i + 1 :]]) - before
                if increase > gain:
                    gain = increase
                    replacement = (i, option)
        if not gain:
            return picks
        i, option = replacement
        picks[i] = option


def main():
    groups = verified("s01-pool")["results"]
    results = {}
    for key, value in groups.items():
        pool = value["pool"]
        game = key.split("-")[0]
        lines = json.loads((W.parent / f"observations/black22-{game}-plan.json").read_bytes())[
            "rows"
        ]
        demand = [(r["frames"] * 1000000 + 29) // 30 for r in lines]
        assert all(duration(h) == d for opts, d in zip(pool, demand, strict=True) for h in opts)
        capacity = sum(b - a for _, a, b in value["bounds"])
        arms = {}
        for name, scarce, penalty, strict in [
            ("strict", False, False, True),
            ("strictScarce", True, False, True),
            ("sequential", False, False, False),
            ("scarce", True, False, False),
            ("penalty", True, True, False),
        ]:
            picks = arrange(pool, scarce, penalty, strict)
            if name == "strict":
                assert [p and p["clip"] for p in picks] == [
                    x["clip"] for x in value["trials"]["first"]
                ]
            arms[name] = dict(picks=picks, **summarize(picks))
        protected = protect(pool, arms["sequential"]["picks"])
        arms["protected"] = dict(picks=protected, **summarize(protected))
        results[key] = dict(capacityUs=capacity, demandUs=sum(demand), arms=arms)
        print(
            key,
            round(capacity / 1e6, 2),
            round(sum(demand) / 1e6, 2),
            [(n, a["filled"], a["first"], round(a["reused"], 2)) for n, a in arms.items()],
        )
    raw = json.dumps(
        dict(version=1, input=(W / "s01-pool.json.sha256").read_text(), results=results)
    ).encode()
    (W / "t02-ranked.json").write_bytes(raw)
    (W / "t02-ranked.json.sha256").write_text(hashlib.sha256(raw).hexdigest(), encoding="ascii")


if __name__ == "__main__":
    main()
