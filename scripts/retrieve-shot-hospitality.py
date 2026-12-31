"""R03/S01. Retrieve a relational clause from the original two runs without timing hints."""

import asyncio
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

r = runpy.run_path(str(Path(__file__).with_name("compare-shot-recall.py")))
s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))
q = runpy.run_path(str(Path(__file__).with_name("retime-shot-fish.py")))
EXPANSIONS = {
    "verb": "招待好友",
    "food": "做出美食",
    "pair": "两人一起吃饭",
    "group": "一群朋友聚会",
    "handover": "一个人把做好的食物递给另一个人",
    "receive": "一个人从另一个人手中接过食物",
    "gift": "两人面对面，一人送出礼物，另一人接收",
}


async def run(root):
    history = q["checked"](r["W"] / "r02.json")
    voice = q["checked"](root / "sync.json")["voices"]["garden"]["text"].strip()
    (row,) = [x for x in history["rows"] if x["scope"] == "town" and x["text"] == voice]
    queries = {"script": voice, "clause": row["parts"][-1], **EXPANSIONS}
    db = await r["SqliteTimelineStore"].open(
        (Path("artifacts") / r["PROJECTS"]["town"]).resolve(), read_only=True
    )
    try:
        tls = [await r["load_searchable_timeline"](db, k) for k in history["sources"]["town"]]
    finally:
        await db.close()
    assert [t.run.run_id for t in tls] == history["sources"]["town"]
    provider = r["Replay"]()
    await provider.prepare(["query: " + text for text in queries.values()])
    plans = {}
    for key, text in queries.items():
        for method, mode in r["MODES"].items():
            result = await r["search_timelines"](
                tuple(tls), text, mode=mode, embedding_provider=provider, top_k=10
            )
            plans[key + "-" + method] = [
                dict(
                    key=h.clip.event_id or h.clip.candidate_id,
                    sha=h.clip.media_id,
                    start=h.clip.source_range.start_us,
                    end=h.clip.source_range.end_us,
                    facts=list(h.clip.observable_facts),
                )
                for h in result.candidates
            ]
    for method in r["MODES"]:
        assert plans["script-" + method] == row["plans"][method]
    for method, hits in row["plans"].items():
        plans["historical-" + method] = hits
    for method in r["MODES"]:
        plans["roles-" + method] = r["merge"](
            [plans[name + "-" + method] for name in ("handover", "receive")]
        )
    out = Path(mkdtemp(dir=root, prefix="relation-"))
    print(out, flush=True)
    s["s"]["lib"]["save"](
        out / "recall.json",
        dict(
            schemaVersion=1,
            history=s["sha"](r["W"] / "r02.json"),
            voice=s["sha"](root / "sync.json"),
            sources=[
                dict(run=t.run.run_id, source=t.run.asset.sha256, count=len(t.events)) for t in tls
            ],
            model=history["model"],
            space=str(provider.engine.space),
            queries=queries,
            plans=plans,
        ),
    )


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1])))
