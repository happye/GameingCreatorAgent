"""V02: split a visible HUD run by appearance alone before spending the OCR budget."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp
from time import perf_counter

import av
import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("score-shot-number-fields.py")))
sched = runpy.run_path(str(Path(__file__).with_name("score-shot-schedules.py")))
read, sha = s["read"], s["sha"]


def vector(path):
    with av.open(str(path)) as src:
        im = next(src.decode(video=0)).to_ndarray(format="gray")
    assert im.shape == (152, 546)
    pixels = im[32:128, 120:408].astype(np.float32).reshape(12, 8, 36, 8).mean(axis=(1, 3))
    pixels -= pixels.mean()
    return (pixels / max(1.0, np.linalg.norm(pixels))).flatten()


def boundary(features):
    n = len(features)
    if n < 2:
        return n
    prefix = features.cumsum(axis=0)
    count = np.arange(1, n)[:, None]
    difference = prefix[:-1] / count - (prefix[-1] - prefix[:-1]) / (n - count)
    gain = (difference**2).sum(axis=1) * count[:, 0] * (n - count[:, 0])
    return int(gain.argmax()) + 1


def select(ids, features, k, mode):
    if k == 0:
        return []
    if k == len(ids):
        return list(ids)
    split = boundary(features) if mode == "split" else len(ids) // 2
    selected = []
    for a, b in ((0, split), (split, len(ids))):
        if len(selected) >= k or a == b:
            continue
        block = features[a:b]
        distance = ((block - block.mean(axis=0)) ** 2).sum(axis=1)
        j = min(range(a, b), key=lambda i: (distance[i - a], abs((i - a + 0.5) / (b - a) - 0.5)))
        selected.append(ids[j])
    while len(selected) < k:
        selected.append(
            max(
                (i for i in ids if i not in selected),
                key=lambda i: min(abs(i - j) for j in selected),
            )
        )
    return sorted(selected)


def probe(root):
    joint = read(root / "joint.json")
    assert sha(root / "wide.json") == joint["inputs"]["wide"]
    original = read(root.parent / "readback.json")
    assert sha(root.parent / "readback.json") == joint["readback"]
    start = perf_counter()
    features = {}
    for x in read(root / "wide.json")["rows"]:
        path = root.parent / x["image"]
        assert sha(path) == x["parent"]
        features[x["video"], x["line"], x["index"]] = vector(path)
    seconds = perf_counter() - start
    print(root.name, len(features), round(seconds, 3))
    cases = []
    for c in joint["results"]["single"]:
        key = c["video"], c["line"]
        raw = [r for r in original["rows"] if (r["video"], r["line"]) == key]
        assert [x["index"] for x in raw] == list(range(len(raw)))
        ids = [i for i, x in enumerate(raw) if x["score"] >= 0.9]
        vec = np.stack([features[(*key, i)] for i in ids])
        visible = [(i, raw[i]["score"], raw[i]["y"]) for i in ids]
        plans = {}
        for offset in range(15):
            grid = [i for i in ids if i % 15 == offset]
            k = len(grid)
            plans[offset] = {
                "grid": grid,
                **{
                    m: sched["choose"](visible, k, m) for m in ("inside", "change", "edge", "score")
                },
                **{m: select(ids, vec, k, m) for m in ("halves", "split")},
            }
            for selected in plans[offset].values():
                assert len(selected) == len(set(selected)) == k and set(selected) <= set(ids)
        cases.append(
            dict(
                video=key[0],
                line=key[1],
                split=ids[boundary(vec)] if len(ids) > 1 else None,
                plans=plans,
            )
        )
    return dict(joint=sha(root / "joint.json"), seconds=seconds, frames=len(features), cases=cases)


def evaluate(root, plan, cases):
    original = read(root.parent / "readback.json")
    joint = read(root / "joint.json")
    assert plan["joint"] == sha(root / "joint.json") and joint["readback"] == sha(
        root.parent / "readback.json"
    )
    results = {}
    for mode in ["original", "phase"]:
        stats = {}
        for item, c, ref in zip(plan["cases"], joint["results"]["single"], cases, strict=True):
            key = item["video"], item["line"]
            assert (
                key == (ref["video"], ref["line"]) == (c["video"], c["line"])
                and ref["hasPair"] == c["target"]
            )
            raw = [r for r in original["rows"] if (r["video"], r["line"]) == key]
            for offset, options in item["plans"].items():
                for method, selection in options.items():
                    rows = []
                    conflicts = []
                    for i in selection:
                        x = dict(raw[i], name=i in c["names"])
                        pair = s["read_line"](x)
                        if (
                            pair
                            and not x["name"]
                            and any(
                                a and a != b
                                for a, b in zip((x["left"], x["right"]), pair, strict=True)
                            )
                        ):
                            conflicts.append(i)
                        rows.append(s["decide"](x, {}, mode))
                    d = sched["details"](rows, tuple(ref["expected"]))
                    stats.setdefault(method, []).append(
                        dict(
                            video=key[0],
                            line=key[1],
                            offset=offset,
                            target=c["target"],
                            budget=len(selection),
                            conflicts=conflicts,
                            strict=bool(d["clean"] and not conflicts),
                            **d,
                        )
                    )
        for method, items in stats.items():
            pos = [x for x in items if x["target"]]
            print(
                mode,
                method,
                sum(x["budget"] for x in pos),
                sum(x["state"] == "correct" for x in pos),
                sum(x["strict"] for x in pos),
                sum(x["state"] != "miss" for x in items if not x["target"]),
            )
        results[mode] = stats
    return results


def main(regular, repair):
    out = Path(mkdtemp(dir=regular, prefix="visual-"))
    print(out, flush=True)
    plan = out / "plan.json"
    s["lib"]["save"](plan, dict(schemaVersion=1, regular=probe(regular), repair=probe(repair)))
    p = read(plan)
    fixed = read(regular.parent / "schedules-v3.json")["cases"]
    stress = [
        dict(
            video=k,
            line=i,
            hasPair=k == "merged",
            expected=["65", "66"] if k == "merged" and i == 31 else ["64", "65"],
        )
        for k in ("draft", "merged")
        for i in (16, 31)
    ]
    s["lib"]["save"](
        out / "results.json",
        dict(
            schemaVersion=1,
            plan=sha(plan),
            schedules=sha(regular.parent / "schedules-v3.json"),
            regular=evaluate(regular, p["regular"], fixed),
            repair=evaluate(repair, p["repair"], stress),
        ),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
