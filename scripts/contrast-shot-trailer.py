"""Contrast related statements against fixed historical captions. No search or export eligibility."""

import asyncio
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import numpy as np


def script(name):
    return runpy.run_path(str(Path(__file__).with_name(name + ".py")))


replay = script("compare-shot-recall")["Replay"]
lib = script("probe-shot-library")
verify = script("review-shot-drafts")["verified"]
pairs = [
    ("子弹命中靶子", "消除敌人的子弹", ["子弹"]),
    ("角色恢复站立姿态", "角色脱战后恢复血量", ["恢复"]),
    ("角色向上跳跃通过方块平台", "角色解开平台上的谜题", ["方块", "跳跃"]),
    ("角色向目标发射光弹", "角色避开敌人发射的光弹", ["光弹", "飞向"]),
    ("角色手持枪械射击", "角色用净化球攻击敌人", ["枪", "射击"]),
]


def score(vec, keys):
    v = np.asarray([vec[k].vector for k in keys], dtype=np.float64)
    return v / np.linalg.norm(v, axis=1, keepdims=True)


async def main(folder):
    d = verify(folder / "review.json")
    assert lib["sha"](folder.parent / "gaps.json") == d["gaps"]
    gaps = verify(folder.parent / "gaps.json")
    events = d["events"]
    queries = ["query: " + q for a, b, _ in pairs for q in (a, b)] + [
        "query: " + r["text"].strip() for r in gaps["lines"] if r["game"] == "nikki"
    ]
    docs = ["passage: " + " ".join(e["facts"]) for e in events]
    engine = replay()
    for j in range(0, len(queries + docs), 48):
        await engine.prepare((queries + docs)[j : j + 48])
    sims = score(engine.emb, queries) @ score(engine.emb, docs).T
    out = Path(mkdtemp(dir=folder, prefix="contrast-"))
    print(out)
    rows = []
    for q, row in zip(queries, sims, strict=True):
        ranks = np.argsort(-row, kind="stable")[:10].tolist()
        rows.append(dict(query=q, top=ranks, hash=engine.emb[q].text_hash, scores=row.tolist()))
    contrasts = []
    for i, (a, _b, words) in enumerate(pairs):
        left, right = rows[2 * i : 2 * i + 2]
        matched = [
            j
            for j, e in enumerate(events)
            if any(all(word in f for word in words) for f in e["facts"])
        ]
        overlap = sorted(set(left["top"]) & set(right["top"]))
        wins = [j for j in matched if left["scores"][j] > right["scores"][j]]
        print(a, matched, len(wins), len(overlap), left["top"][:3], right["top"][:3])
        contrasts.append(dict(words=words, matched=matched, overlap=overlap, wins=wins))
    for row in rows[2 * len(pairs) :]:
        print(row["query"][:15], row["top"][:3])
    lib["save"](
        out / "contrast.json",
        dict(
            schemaVersion=1,
            source=lib["sha"](folder / "review.json"),
            space=str(engine.engine.space),
            hashes=[engine.emb[t].text_hash for t in docs],
            rows=rows,
            contrasts=contrasts,
        ),
    )


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
