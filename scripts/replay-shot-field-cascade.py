"""Replay actual OCR misses at detected positions. No reference labels in inference."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

study = runpy.run_path(str(Path(__file__).with_name("score-shot-local-fields.py")))
s = study["s"]
# Visual review of predicted crops. These have no COMBO or DAMAGE line.
EMPTY = set(
    "184 189 267 327 328 354 372 482 530 670 821 830 832 869 924 930 931 932 933 1016 1049 1385 1478".split()
)
UNSCORED = set("418 446 447 448 552".split())


def evaluate(truth, base, rows, mode):
    pred = dict(base)
    invalid = []
    for k, row in rows.items():
        value = row[mode]
        if value.get("invalid"):
            invalid.append(k)
        else:
            pred[k] = value["damage"]
    hits = [k for k, v in truth.items() if pred.get(k) == v]
    wrong = {k: [v, pred[k]] for k, v in truth.items() if pred.get(k) is not None and pred[k] != v}
    blank = [k for k in truth if pred.get(k) is None and k not in invalid]
    positive_invalid = sorted(set(truth).intersection(invalid), key=int)
    assert len(hits) + len(wrong) + len(blank) + len(positive_invalid) == len(truth)
    spurious = {
        k: rows[k][mode]
        for k in sorted(EMPTY, key=int)
        if k in rows and any(rows[k][mode][f] is not None for f in ("damage", "combo"))
    }
    missing_controls = sorted(EMPTY.intersection(invalid), key=int)
    covered = sorted({truth[k] for k in hits})
    out = dict(
        hits=hits,
        wrong=wrong,
        blank=blank,
        positiveInvalid=positive_invalid,
        values=covered,
        uncovered=sorted(set(truth.values()) - set(covered)),
        falsePositive=spurious,
        invalidControls=missing_controls,
        unscored={k: pred.get(k) for k in sorted(UNSCORED, key=int)},
    )
    print(
        mode,
        len(hits),
        wrong,
        len(blank),
        len(positive_invalid),
        len(covered),
        len(spurious),
        len(missing_controls),
        out["unscored"],
    )
    return out


def replay(root, reference, size, batch):
    assert (
        s["sha"](root / "inputs.json")
        == "2fb871ab0148d56c69a554dd8cffbb660b10d128a9544622aad1704a56401327"
    )
    assert (
        s["sha"](reference / "bind.json")
        == "44fdc012a8f67da7aa55034312fcdbe6ba381283a6025936c74e700a095e5637"
    )
    numbers = s["read"](root.parent / "numbers.json")
    assert numbers["parent"] == s["sha"](root.parent.parent / "search.json")
    refs = s["read"](reference / "bind.json")["references"]
    truth = {i: v for group in refs.values() for i, v in group.items() if int(i) > 326}
    records = numbers["records"]
    base = {k: v["value"] for k, v in records.items() if v["value"] is not None}
    assert set(records) - set(truth) == EMPTY | UNSCORED
    assert len(truth) == 134 and len(base) == 78 and all(truth[k] == v for k, v in base.items())
    outputs = {"ocr": evaluate(truth, base, {}, "ocr")}
    for policy in ("strict", "digits"):
        print(policy)
        frames, rows, meta = study["collect"](
            root, size, batch, False, policy == "digits", ("large", "crop")
        )
        assert set(frames) == set(records) - set(base)
        for k, v in frames.items():
            v.update(damage=truth.get(k), absent=k in EMPTY)
        study["score"](frames, rows, ("large", "crop"))
        results = {mode: evaluate(truth, base, rows, mode) for mode in ("crop", "large", "paired")}
        outputs[policy] = dict(results=results, rows=rows, **meta)
    out = Path(mkdtemp(dir=root, prefix="cascade-"))
    s["s"]["lib"]["save"](
        out / "cascade.json",
        dict(
            schemaVersion=1,
            inputs=s["sha"](root / "inputs.json"),
            reference=s["sha"](reference / "bind.json"),
            results=outputs,
        ),
    )
    print(out)


if __name__ == "__main__":
    replay(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], int(sys.argv[4]))
