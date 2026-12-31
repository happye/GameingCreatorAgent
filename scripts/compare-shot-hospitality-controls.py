"""R03 hospitality query controls. Only propose local inspection, never confirm a transfer."""

import asyncio
import re
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

t = runpy.run_path(str(Path(__file__).with_name("retrieve-shot-hospitality.py")))
r = t["r"]
s = t["s"]
loc = runpy.run_path(str(Path(__file__).with_name("locate-shot-hospitality.py")))

TESTS = {
    "positive": (
        "做出更高级的美食招待好友。",
        "把蛋糕递给面前的朋友。",
        "她把做好的甜点交到对方手中。",
        "好友从她手里接过一盘食物。",
        "两人面对面，一个人递出餐盘，另一个人接过去。",
        "用点心款待来做客的朋友。",
        "她把一盘蛋糕送到同伴手上。",
        "做好饭菜后端给客人。",
        "客人接过主人递来的甜品。",
        "把刚出炉的蛋糕分享给朋友。",
        "做出一道菜，请好友尝尝。",
        "做了好吃的给朋友送去。",
    ),
    "single": (
        "她一个人吃蛋糕。",
        "坐在厨房里用勺子进食。",
        "端着托盘看向镜头。",
        "角色自己拿起盘子。",
        "一个人在野外吃甜点。",
        "给自己做一道菜，端到桌上。",
    ),
    "near": (
        "好友们聚在一起。",
        "两个人站在蛋糕旁。",
        "一群人围着餐桌聊天。",
        "两个人一起吃饭。",
        "他把礼物交给好友。",
        "她给对方展示了一个蛋糕图案。",
    ),
    "negative": (
        "她没有把蛋糕递给朋友。",
        "不要展示递给好友蛋糕的场面。",
        "没有招待好友，只是自己吃。",
        "不需要交接餐盘。",
        "朋友拒绝接过她递来的甜品。",
        "本来想把食物送给朋友，最后没送。",
    ),
    "misleading": (
        "把蛋糕递给桌旁的小狗。",
        "把餐盘放上桌，再去找朋友。",
        "把制作蛋糕的方法分享给朋友。",
        "把蛋糕的照片送给好友。",
        "朋友把空盘子还给她。",
        "她把食物送给好友了吗？",
    ),
}
OFFER = re.compile("递|交到|交给|接过|接走|送给|送到|送去|招待|款待|端给|分享给|请.{0,5}尝")
PERSON = re.compile("朋友|好友|对方|同伴|客人|主人|来宾|另一个人|两人")
FOOD = re.compile("甜点|餐盘|一道菜|好吃的|吃的|美食|餐食|食物|蛋糕|甜品|点心|饭菜")
EXCLUDE = re.compile("没有|没送|不要|不需|拒绝|不曾|未曾|并未|照片|方法|教程|图案|[?？]|吗|本来想")


def intent(text):
    return bool(
        OFFER.search(text)
        and PERSON.search(text)
        and FOOD.search(text)
        and not EXCLUDE.search(text)
    )


async def run(root, challenge=False):
    tests = (
        runpy.run_path(str(Path(__file__).with_name("shot-hospitality-challenge.py")))["TESTS"]
        if challenge
        else TESTS
    )
    history = t["q"]["checked"](r["W"] / "r02.json")
    sources = history["sources"]["town"]
    bank = {}
    for project in r["PROJECTS"].values():
        db = await r["SqliteTimelineStore"].open(
            (Path("artifacts") / project).resolve(), read_only=True
        )
        try:
            for rid, _ in await db.list_runs():
                if rid in r["BANK"]:
                    bank[rid] = await r["load_searchable_timeline"](db, rid)
        finally:
            await db.close()
    assert len(bank) == 7 and sum(len(x.events) for x in bank.values()) == 284
    provider = r["Replay"]()
    aux = t["EXPANSIONS"]["handover"]
    await provider.prepare(
        ["query: " + x for x in [aux, *(q for group in tests.values() for q in group)]]
    )
    out = Path(mkdtemp(dir=root, prefix="controls-"))
    print(out, flush=True)
    results = {}
    for scope, ids in [("town", sources), ("mixed", r["BANK"])]:
        cache = {}

        async def find(text, cache=cache, ids=ids):
            if text not in cache:
                result = await r["search_timelines"](
                    tuple(bank[k] for k in ids),
                    text,
                    mode="hybrid",
                    embedding_provider=provider,
                    top_k=10,
                )
                cache[text] = [
                    dict(
                        key=h.clip.event_id or h.clip.candidate_id,
                        sha=h.clip.media_id,
                        start=h.clip.source_range.start_us,
                        end=h.clip.source_range.end_us,
                        facts=list(h.clip.observable_facts),
                    )
                    for h in result.candidates
                ]
            return cache[text]

        rows = []
        for label, sentences in tests.items():
            for text in sentences:
                raw = await find(text)
                match = [x for x in raw if all(loc["signals"](x).values())]
                guarded = match if intent(text) else []
                fallback = guarded
                if not guarded and intent(text):
                    fallback = [x for x in await find(aux) if all(loc["signals"](x).values())]
                rows.append(
                    dict(
                        label=label,
                        text=text,
                        intent=intent(text),
                        raw=raw,
                        match=match,
                        guarded=guarded,
                        fallback=fallback,
                    )
                )
        results[scope] = rows
        print(scope, len(cache), flush=True)
    s["s"]["lib"]["save"](
        out / "controls.json",
        dict(
            schemaVersion=1,
            challenge=challenge,
            parent=s["sha"](root / "recall.json"),
            sources={k: bank[k].run.asset.sha256 for k in bank},
            aux=aux,
            space=str(provider.engine.space),
            results=results,
        ),
    )


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1]), "--challenge" in sys.argv))
