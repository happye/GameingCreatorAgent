"""Score text routing independently of retrieved images. E5 trains only on development prompts."""

import asyncio
import json
import re
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import numpy as np

c = runpy.run_path(str(Path(__file__).with_name("compare-shot-hospitality-controls.py")))
s = c["s"]


def metrics(rows):
    pos = [x for x in rows if x["positive"]]
    neg = [x for x in rows if not x["positive"]]
    return {
        kind: dict(
            tp=sum(x["pred"][kind] is True for x in pos),
            fp=sum(x["pred"][kind] is True for x in neg),
            invalid=sum(x["pred"][kind] is None for x in rows),
        )
        for kind in rows[0]["pred"]
    }


async def vectors(root, folders):
    data = [s["read"](f / "controls.json") for f in folders]
    provider = c["r"]["Replay"]()
    seq = [x for d in data for x in d["results"]["town"]]
    await provider.prepare(["query: " + x["text"] for x in seq])
    X = np.asarray([provider.emb["query: " + x["text"]].vector for x in seq])
    X /= np.linalg.norm(X, axis=1, keepdims=True)
    dev = len(data[0]["results"]["town"])
    labels = np.array([x["label"] == "positive" for x in seq[:dev]])
    reports = []
    for j, d in enumerate(data):
        rows = []
        for i, x in enumerate(d["results"]["town"]):
            index = sum(len(y["results"]["town"]) for y in data[:j]) + i
            keep = np.arange(dev) != index
            sim = X[:dev][keep] @ X[index]
            y = labels[keep]
            center = [X[:dev][keep][y == flag].mean(axis=0) for flag in (False, True)]
            sims = [float(X[index] @ u / np.linalg.norm(u)) for u in center]
            pred = dict(
                rule=x["intent"],
                nearest=bool(y[sim.argmax()]),
                five=bool(y[np.argsort(-sim)[:5]].sum() >= 3),
                centroid=sims[1] > sims[0],
            )
            rows.append(
                dict(
                    text=x["text"],
                    positive=x["label"] == "positive",
                    pred=pred,
                    margin=sims[1] - sims[0],
                )
            )
        print(j, metrics(rows))
        reports.append(rows)
    out = Path(mkdtemp(dir=root, prefix="routing-"))
    print(out)
    s["s"]["lib"]["save"](
        out / "routing.json",
        dict(
            schemaVersion=1,
            inputs=[s["sha"](f / "controls.json") for f in folders],
            space=str(provider.engine.space),
            reports=reports,
        ),
    )


def parse(raw, n):
    text = raw.removesuffix("[end of text]").strip()
    try:
        rows = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text))
    except ValueError:
        return [None] * n
    if (
        type(rows) is not list
        or len(rows) != n
        or any(
            type(x) is not list or not x or type(x[0]) is not int or x[0] != j
            for j, x in enumerate(rows)
        )
    ):
        return [None] * n
    return [
        x if len(x) == 3 and type(x[1]) is int and x[1] in (0, 1) and type(x[2]) is str else None
        for x in rows
    ]


def score(root, run):
    base = s["read"](root / "routing.json")
    plan = s["read"](run / "plan.json")
    assert base["inputs"] == plan["inputs"]
    receipts = {}
    for j, items in enumerate(plan["groups"]):
        path = run / f"batch-{j}.json"
        b = s["read"](path)
        assert b["parent"] == s["sha"](run / "plan.json")
        receipts[path.name] = s["sha"](path)
        expected = json.dumps([[i, x[2]] for i, x in enumerate(items)], ensure_ascii=False)
        assert expected in b["prompt"] and plan["template"] in b["prompt"]
        for (d, i, text), answer in zip(items, parse(b["raw"], len(items)), strict=True):
            row = base["reports"][d][i]
            assert row["text"] == text and "model" not in row["pred"]
            row["pred"]["model"] = bool(answer[1]) if answer else None
            row["object"] = answer[2] if answer else None
    for i, rows in enumerate(base["reports"]):
        assert all("model" in x["pred"] for x in rows)
        print(
            i,
            metrics(rows)["model"],
            [(k, x["object"]) for k, x in enumerate(rows) if x["pred"]["model"] != x["positive"]],
        )
    out = Path(mkdtemp(dir=root, prefix="model-"))
    s["s"]["lib"]["save"](
        out / "scores.json",
        dict(
            schemaVersion=1,
            base=s["sha"](root / "routing.json"),
            plan=s["sha"](run / "plan.json"),
            receipts=receipts,
            reports=base["reports"],
        ),
    )
    print(out)


if __name__ == "__main__":
    if len(sys.argv) == 3:
        score(*map(Path, sys.argv[1:]))
    else:
        asyncio.run(vectors(Path(sys.argv[1]), list(map(Path, sys.argv[2:]))))
