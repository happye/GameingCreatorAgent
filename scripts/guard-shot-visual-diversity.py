"""Constrained top-three reranking on fixed S01 pools, preserving the leading clip and cue coverage."""

import runpy
import sys
from itertools import combinations
from pathlib import Path
from tempfile import mkdtemp

v = runpy.run_path(str(Path(__file__).with_name("compare-shot-visual-diversity.py")))
s = v["s"]
read, sha = s["read"], s["sha"]


def cues(t):
    return {("word", w) for w in t["overlap"]} | {
        ("action", a) for a in t["required"] if a not in t["missing"]
    }


def rerank(spans, checks, limit, blocked=()):
    n = min(3, len(spans))
    base = tuple(range(n))
    if n < 3 or set(base) & set(blocked):
        return base

    def evidence(ids):
        return set().union(*(cues(checks[i]) for i in ids))

    def clean(ids):
        return sum(not c["missing"] and not c["hold"] for c in (checks[i] for i in ids))

    def coverage(ids):
        return v["union"]([spans[i] for i in ids])

    old = evidence(base)
    best = base
    for a, b in combinations(range(1, min(len(spans), limit)), 2):
        group = (0, a, b)
        if set(group) & set(blocked):
            continue
        if not old <= evidence(group) or clean(group) < clean(base):
            continue
        if coverage(group) > coverage(best):
            best = group
    return best


def main(root, axis, protect=True, strict=True):
    review = s["script"]("replay-shot-drafts")["review"]
    d = read(root / "diversity.json")
    assert d["axis"] == sha(axis / "visual.json")
    offsets = read(axis / "visual.json")["offsets"]
    base = root.parents[2]
    pool = s["alloc"]["verified"]("s01-pool")
    guard = s["alloc"]["verified"]("s01-guard")
    assert (
        sha(base / "s01-pool.json") == d["pool"] and sha(base / "s01-guard.json") == pool["input"]
    )
    plans = read(root.parents[1] / "drafts.json")["games"]
    rows = []
    for game, plan in plans.items():
        for mode in ("semantic", "hybrid"):
            trials = pool["results"][game + "-" + mode]["pool"]
            for i, (line, hits) in enumerate(zip(plan["lines"], trials, strict=True), 1):
                (q,) = [
                    x
                    for x in guard["rows"]
                    if x["query"] == line["text"]
                    and x["mode"] == mode
                    and x["kind"] == "draft"
                    and x["game"] == game
                ]
                selected = [q["checks"][h["rank"] - 1] for h in hits]
                spans = [
                    (h["clip"]["sourceSha256"], h["clip"]["startUs"], h["clip"]["endUs"])
                    for h in hits
                ]
                if game == "atom":
                    spans = v["view"](spans, offsets)
                blocked = [
                    j
                    for j, h in enumerate(hits)
                    if review(line["text"], h, guard["legacy"]).get("accepted") is False
                ]
                excluded = (
                    [j for j, t in enumerate(selected) if j >= 3 and (t["hold"] or t["missing"])]
                    if strict
                    else []
                )
                arms = {}
                for limit in (3, 4, 5, 10):
                    head = rerank(spans, selected, limit, (blocked if protect else []) + excluded)
                    value = v["union"]([spans[j] for j in head])
                    if game == "atom" and limit == 3:
                        (ref,) = [x for x in d["rows"] if x.get("index") == i and x["mode"] == mode]
                        assert value == ref["cut"]["base"]["unique"]
                    arms[str(limit)] = dict(
                        indices=head,
                        ranks=[hits[j]["rank"] for j in head],
                        duration=value,
                        words=sorted(set().union(*(cues(selected[j]) for j in head))),
                    )
                rows.append(
                    dict(
                        game=game, mode=mode, index=i, arms=arms, blocked=blocked, excluded=excluded
                    )
                )
            group = [r["arms"] for r in rows if r["game"] == game and r["mode"] == mode]
            print(
                game,
                mode,
                [
                    (
                        k,
                        round(sum(t[k]["duration"] for t in group) / 1e6, 2),
                        sum(t[k]["indices"] != t["3"]["indices"] for t in group),
                        sum(sum(t[k]["indices"]) - sum(t["3"]["indices"]) for t in group),
                    )
                    for k in ("3", "4", "5", "10")
                ],
            )
    out = Path(mkdtemp(dir=root, prefix="guard-"))
    s["lib"]["save"](
        out / "guard.json",
        dict(
            schemaVersion=3,
            protect=protect,
            strict=strict,
            input=sha(root / "diversity.json"),
            rows=rows,
        ),
    )
    print(out)


if __name__ == "__main__":
    main(
        *map(Path, sys.argv[1:3]),
        protect="--unprotected" not in sys.argv[3:],
        strict="--group-only" not in sys.argv[3:],
    )
