"""Check extra detected line margins without changing the original development denominator."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

chain = runpy.run_path(str(Path(__file__).with_name("replay-shot-field-cascade.py")))
study = chain["study"]
s = chain["s"]
EXTRA = {"534": 217, "535": 195, "536": 194, "537": 238, "538": 306, "539": 349}
NEG = {str(k) for k in (372, *range(454, 461), *range(599, 606))}


def replay(root, cascade, reference, size, batch, policy="digits"):
    assert policy in ("digits", "isolated")
    assert (
        s["sha"](root / "inputs.json")
        == "a3acf49158e903857965d7a738bff5963803e90ae15e64f6a0bc78e10feebd37"
    )
    old = s["read"](cascade / "cascade.json")
    assert old["reference"] == s["sha"](reference / "bind.json")
    assert old["inputs"] == s["sha"](cascade.parent / "inputs.json")
    original = old["results"]["digits"]
    frames, rows, meta = study["collect"](
        root, size, batch, False, True, ("large", "crop"), policy == "isolated"
    )
    assert meta["identity"] == original["identity"]
    refs = s["read"](reference / "bind.json")["references"]
    truth = {i: v for group in refs.values() for i, v in group.items() if int(i) > 326}
    fixed = set(frames) & set(truth)
    assert len(fixed) == 7 and set(frames) == fixed | set(EXTRA) | NEG | {"414"}
    for k, v in frames.items():
        v.update(damage=truth.get(k, EXTRA.get(k)), absent=k in NEG)
    scores = study["score"](frames, rows, ("large", "crop"))
    summary = {}
    for mode, report in scores.items():
        good = set(report["damage"]["correct"])
        base = original["results"][mode]
        assert fixed <= set(base["blank"])
        known = set(base["hits"]) | (fixed & good)
        wrong = set(base["wrong"]) | (fixed & set(report["damage"]["wrong"]))
        summary[mode] = dict(
            correct=len(known),
            wrong=sorted(wrong),
            distinct=len({truth[k] for k in known}),
            extra=sorted(set(EXTRA) & good),
            obscured=rows["414"][mode],
        )
        print(mode, summary[mode])
    out = Path(mkdtemp(dir=root, prefix="margin-"))
    s["s"]["lib"]["save"](
        out / "margin.json",
        dict(
            schemaVersion=1,
            policy=policy,
            inputs=s["sha"](root / "inputs.json"),
            cascade=s["sha"](cascade / "cascade.json"),
            summary=summary,
            results=scores,
            rows=rows,
            extra=EXTRA,
            **meta,
        ),
    )
    print(out)


if __name__ == "__main__":
    replay(*map(Path, sys.argv[1:4]), sys.argv[4], int(sys.argv[5]), *sys.argv[6:])
