"""Send only OCR gaps to a fresh local batch and compare with the original mixed-batch predictions."""

import random
import runpy
import shutil
import sys
from pathlib import Path
from tempfile import mkdtemp

a = runpy.run_path(str(Path(__file__).with_name("score-shot-counter-arrows.py")))
s = a["s"]
read, sha = a["read"], a["sha"]


def targets(folder, roots):
    raw = read(folder / "readback.json")
    chosen = []
    for root in roots:
        inputs = read(root / "inputs.json")
        mapping = read(root / "mapping.json")
        assert mapping["input"] == sha(root / "inputs.json") and inputs["readback"] == sha(
            folder / "readback.json"
        )
        for j, i in enumerate(mapping["frames"]):
            row = a["fields"]["decide"](raw["rows"][i], {}, "phase")
            assert row["frame"] == i
            if not row["name"] and (not row["left"] or not row["right"]):
                p = root / f"native-{j}.png"
                assert sha(p) == inputs["frames"][str(j)]["images"]["native"]
                chosen.append((i, p))
    random.Random(73).shuffle(chosen)
    assert len(set(i for i, _ in chosen)) == len(chosen)
    return chosen


def prepare(folder, *roots):
    chosen = targets(folder, roots)
    out = Path(mkdtemp(dir=roots[0].parent, prefix="gaps-"))
    print(out, flush=True)
    items = {}
    for j, (_, p) in enumerate(chosen):
        dest = out / f"native-{j}.png"
        shutil.copyfile(p, dest)
        assert sha(p) == sha(dest)
        items[j] = dict(images=dict(native=sha(dest)), absent=None)
    s["r"]["lib"]["save"](
        out / "inputs.json",
        dict(schemaVersion=1, frames=items, readback=sha(folder / "readback.json")),
    )
    s["r"]["lib"]["save"](
        out / "mapping.json",
        dict(
            schemaVersion=1,
            frames=[i for i, _ in chosen],
            parents=[sha(p / "mapping.json") for p in roots],
            input=sha(out / "inputs.json"),
        ),
    )
    print(len(chosen), flush=True)
    return out


def assess(out, folder, *audits):
    mapping = read(out / "mapping.json")
    inputs = read(out / "inputs.json")
    assert mapping["input"] == sha(out / "inputs.json") and inputs["readback"] == sha(
        folder / "readback.json"
    )
    roots = [p.parent for p in audits]
    assert mapping["parents"] == [sha(p / "mapping.json") for p in roots]
    frames = mapping["frames"]
    assert frames == [i for i, _ in targets(folder, roots)]
    strict, adjusted, meta = a["collect"](out, inputs, "native", 6, False, "4b")
    baseline = {}
    mixed = {}
    sparse = {}
    rejected = []
    for audit in audits:
        result = read(audit / "audit.json")
        assert result["mapping"] == sha(audit.parent / "mapping.json")
        assert result["meta"]["4b-native-6-forward"]["identity"] == meta["identity"]
        for i, pair in result["results"]["phase"].items():
            baseline[int(i)] = tuple(pair)
            v = result["results"]["4b-native-6-forward-digits"][i]
            mixed[int(i)] = tuple(v) if v else None
    sparse.update(baseline)
    flips = []
    for j, i in enumerate(frames):
        pair = adjusted[j]
        if mixed[i] != pair:
            flips.append(i)
        if pair is None or any(
            x is not None and x != y for x, y in zip(baseline[i], pair, strict=True)
        ):
            rejected.append(i)
        else:
            sparse[i] = pair
    scores = {
        k: a["summarize"](v) for k, v in dict(ocr=baseline, full=mixed, limited=sparse).items()
    }
    for k, x in scores.items():
        print(k, x)
    print("changed", flips, "rejected", rejected, "seconds", meta["seconds"])
    dest = Path(mkdtemp(dir=out, prefix="comparison-"))
    s["r"]["lib"]["save"](
        dest / "comparison.json",
        dict(
            schemaVersion=1,
            mapping=sha(out / "mapping.json"),
            audits=[sha(p / "audit.json") for p in audits],
            scores=scores,
            flips=flips,
            rejected=rejected,
            strict=strict,
            adjusted=adjusted,
            meta=meta,
            sparse=sparse,
        ),
    )
    print(dest)


if __name__ == "__main__":
    if sys.argv[1] == "prepare":
        prepare(*map(Path, sys.argv[2:]))
    elif sys.argv[1] == "run":
        s["run"](Path(sys.argv[2]), forms="native")
    else:
        assess(*map(Path, sys.argv[1:]))
