"""Determine an early rejection order using first-battle OCR only. Never accept early."""

import re
import runpy
import sys
from itertools import permutations
from pathlib import Path
from tempfile import mkdtemp

m = runpy.run_path(str(Path(__file__).with_name("extend-shot-burst.py")))
s = m["s"]


def evaluate(data, order):
    seen = []
    for i, mode in enumerate(order, 1):
        text = data[mode]["text"]
        if re.fullmatch("[0-9]{3,4}", text):
            seen.append(int(text))
        if len(set(seen)) > 1 or len(seen) + len(order) - i < 2:
            return None, i
    return seen[0], len(order)


def run(root):
    source = s["read"](root / "plans.json")
    numbers = s["read"](root.parent / "numbers.json")
    assert source["parent"] == s["sha"](root.parent / "numbers.json")
    first = s["read"](root.parents[3] / "fields.json")
    training = [x["data"] for i, x in first["records"].items() if 302 <= int(i) <= 326]
    order = min(
        permutations(sorted(training[0])), key=lambda o: sum(evaluate(x, o)[1] for x in training)
    )
    print(order, sum(evaluate(x, order)[1] for x in training))
    rows = numbers["records"]
    counts = {}
    for i, x in rows.items():
        value, count = evaluate(x["data"], order)
        assert value == x["value"]
        counts[int(i)] = count
    for key, ids in [
        ("all", list(counts)),
        ("pool", source["pool"]),
        *(
            (k, v["frames"])
            for k, v in source["results"].items()
            if k in ["fixed", "18-keep-shape", "36-keep-shape"]
        ),
    ]:
        print(
            key,
            len(ids) * 4,
            sum(counts[i] for i in ids),
            [sum(counts[i] >= n for i in ids) for n in range(1, 5)],
        )
    out = Path(mkdtemp(dir=root, prefix="early-"))
    s["s"]["lib"]["save"](
        out / "counts.json",
        dict(
            schemaVersion=1,
            parent=s["sha"](root / "plans.json"),
            training=s["sha"](root.parents[3] / "fields.json"),
            order=order,
            counts=counts,
        ),
    )
    print(out)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
