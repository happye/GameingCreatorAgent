"""Audit condition and result matching separately from successful parsing."""

import json
import re
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

pr = runpy.run_path(str(Path(__file__).with_name("probe-shot-award.py")))
parse = runpy.run_path(str(Path(__file__).with_name("score-shot-handoff-intent.py")))["parse"]
read, sha = pr["read"], pr["sha"]


def decode(text, n, kind):
    raw = text.removesuffix("[end of text]").strip()
    if kind == "binary":
        try:
            v = json.loads(raw)
        except ValueError:
            return [None] * n
        if not isinstance(v, list) or len(v) != n:
            return [None] * n
        return [i if type(i) is int and i in (0, 1) else None for i in v]
    rows = parse(raw, n)
    if kind == "wrap" and all(t is None for t in rows):
        rows = parse("[" + raw + "]", n)
    return [r[1] if r is not None else None for r in rows]


def predictions(root, path, kind):
    plan = read(path / "plan.json")
    source = root / "sentences.json"
    assert plan["inputs"] == [sha(source)] and ("grammars" in plan) == (kind == "binary")
    values = read(source)["texts"]
    answers = {}
    receipts = []
    seconds = 0
    for j, g in enumerate(plan["groups"]):
        f = path / f"batch-{j}.json"
        b = read(f)
        assert b["parent"] == sha(path / "plan.json")
        receipts.append(sha(f))
        seconds += b["seconds"]
        preds = decode(b["raw"], len(g), kind)
        for (_, idx, text), v in zip(g, preds, strict=True):
            assert idx not in answers and text == values[idx]
            answers[idx] = v
    return dict(
        kind=kind,
        pred=[answers[i] for i in range(len(values))],
        batches=receipts,
        plan=sha(path / "plan.json"),
        seconds=seconds,
    )


# A broad word screen checks for missing support. Passing it cannot prove the causal link.
FIELDS = {
    "A": ("装扮|穿搭|搭配|换装", "得分|分数|评分|高分|[一二三四五六七八九十百0-9]分"),
    "B": ("评级|评为|获评|等第|星级|[一二三四五]星", "奖励|奖品|宝箱|领奖|获得|到账"),
    "C": ("跳|跃", "材料|道具|装扮|衣服|发饰|头饰|布料|染料|丝线"),
    "D": ("养成|培育|培养|成长|进阶", "奖励|礼物|成长礼|宝箱|领取|获得|到账"),
}


def screen(row):
    return all(re.search(expr, row["obs"]) for expr in FIELDS[row["key"]])


def report(rows, pred):
    samples = [(r["positive"], y) for r, y in zip(rows, pred, strict=True) if "positive" in r]
    corpus = [(r, y) for r, y in zip(rows, pred, strict=True) if "hits" in r]
    return dict(
        tp=sum(y == 1 and a for a, y in samples),
        fp=sum(y == 1 and not a for a, y in samples),
        invalid=sum(y is None for _, y in samples),
        realYes=sum(y == 1 for _, y in corpus),
        realInvalid=sum(y is None for _, y in corpus),
        realClearYes=sum(y == 1 and any(h["clear"] for h in r["hits"]) for r, y in corpus),
    )


def main(root, *paths):
    rows = read(root / "sentences.json")["rows"]
    arms = [dict(kind="fields", pred=[int(screen(r)) for r in rows])]
    for path in paths:
        binary = "grammars" in read(path / "plan.json")
        for kind in ["binary"] if binary else ["strict", "wrap"]:
            a = predictions(root, path, kind)
            arms.append(a)
            if binary:
                arms.append(
                    dict(
                        kind="fields+binary",
                        pred=[y if screen(r) else 0 for r, y in zip(rows, a["pred"], strict=True)],
                    )
                )
    for a in arms:
        a["summary"] = report(rows, a["pred"])
        print(a["kind"], a["summary"], round(a.get("seconds", 0), 2))
    out = Path(mkdtemp(dir=root, prefix="score-"))
    pr["save"](
        out / "summary.json",
        dict(schemaVersion=1, input=sha(root / "sentences.json"), arms=arms, fields=FIELDS),
    )
    print(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]), *map(Path, sys.argv[2:]))
