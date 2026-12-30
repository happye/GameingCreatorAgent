"""Apply V02 schedules unchanged to the remaining sources, counting gains and losses separately."""

import runpy
import sys
from bisect import bisect_left
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
study = s["script"]("compare-shot-sampling")
read, sha = s["read"], s["sha"]


def present(ts, intervals):
    return {i for i, (a, b) in enumerate(intervals) if bisect_left(ts, a) < bisect_left(ts, b)}


def report(item, ts):
    base = item["base"]
    duration = item["identity"]["duration"]
    edges = item["edges"]
    intervals = list(zip([0, *edges], [*edges, duration], strict=True))
    prior = present(base, intervals)
    cur = present(ts, intervals)
    short = {i for i, (a, b) in enumerate(intervals) if b - a <= 500000}
    ordinary = []
    for phase in (0, 100000, 250000, 400000):
        windows = [(a, a + 500000) for a in range(phase, duration - 499999, 500000)]
        old = present(base, windows)
        now = present(ts, windows)
        ordinary.append(
            dict(
                total=len(windows),
                before=len(old),
                after=len(now),
                lost=len(old - now),
                gained=len(now - old),
            )
        )
    assert set(ts) <= set(item["times"]) and ts == sorted(set(ts))
    metrics = study["measure"](ts, duration, edges)
    assert metrics["short"] == [len(cur & short), len(short)]
    return dict(
        count=len(ts),
        maxGap=metrics["maxGap"],
        short=metrics["short"],
        windows=ordinary,
        gained=sorted((cur - prior) & short),
        lost=sorted((prior - cur) & short),
        longLost=sorted(prior - cur - short),
        missed=sorted(short - cur),
        times=ts,
    )


def replay(item):
    result = {}
    scores = dict.fromkeys(item["times"], 0.0)
    for key in ("fixed", "cut", "cutGuard", "missingGuard"):
        for extra in (0, round(len(item["base"]) / 10)):
            ts = study["allocate"](
                item["base"], scores, item["edges"], item["identity"]["duration"], key, extra
            )
            assert len(ts) == len(item["base"]) + extra
            result[key + ("Plus" if extra else "")] = report(item, ts)
    return result


def summarize(rows):
    for key in next(iter(rows.values())):
        values = [x[key] for x in rows.values()]
        print(
            key,
            sum(v["count"] for v in values),
            sum(v["short"][0] for v in values),
            sum(v["short"][1] for v in values),
            [sum(len(v[k]) for v in values) for k in ["gained", "lost", "longLost"]],
            [sum(v["windows"][i]["lost"] for v in values) for i in range(4)],
            max(v["maxGap"] for v in values),
        )


def main(folder):
    index = read(folder / "sources.json")
    rows = {}
    for key, digest in index["records"].items():
        p = folder / (key + ".json")
        assert sha(p) == digest
        item = read(p)
        rows[key] = replay(item)
    summarize(rows)
    out = Path(mkdtemp(dir=folder, prefix="arms-"))
    print(out)
    s["lib"]["save"](
        out / "arms.json", dict(schemaVersion=1, source=sha(folder / "sources.json"), rows=rows)
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
