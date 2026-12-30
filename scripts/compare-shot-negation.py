"""Measure the effect of scope on existing E5 retrieval. Offline single-process experiment."""

import asyncio
import re
import runpy
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch

import gamingcreator.application.retrieval as ret
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore


def script(name):
    return runpy.run_path(str(Path(__file__).with_name(name + ".py")))


studio = script("replay-shot-choice")
r2 = script("compare-shot-recall")
lib = script("probe-shot-library")
original = ret._NEGATIVE_QUERY_INTENT
# Keep explicit exclusions in any clause. Test title and non-action idioms separately.
HARD = re.compile(
    r"没有|未见|未观察到|避免|禁止|排除|不要|不能|不许|不得|不想|不需要|无需|无须|别再|并非|\b(?:no|not|without|avoid|exclude|excluding|except|never)\b",
    re.I,
)


class Scoped:
    def __init__(self, mode):
        self.mode = mode

    def search(self, text):
        if not original.search(text) or not ret._query_actions(text):
            return original.search(text)
        if HARD.search(text):
            return original.search(text)
        text = re.sub(r"《[^《》\n]{1,40}》", lambda m: m.group().replace("无限", "  "), text)
        if self.mode == "title":
            return original.search(text)
        text = re.sub("意想不到|无意中|高低不平", " ", text)
        if self.mode == "idioms":
            return original.search(text)
        clauses = re.split("[，。；！、,;!?？]", text)
        # Conservative probe. Exclusions in other clauses can refer back to an action.
        if any(original.search(c) and ret._query_actions(c) for c in clauses):
            return original.search(text)
        if any(
            original.search(re.sub("不会感到枯燥|不会觉得枯燥|不枯燥", " ", c)) for c in clauses
        ):
            return original.search(text)
        return None


async def main():
    w = studio["W"]
    folder = Path(mkdtemp(dir=w, prefix="scope-"))
    print(folder, flush=True)
    base = studio["verified"]("r03")
    rows = [r for r in base["rows"] if r["kind"] == "draft"]
    provider = r2["Replay"]()
    await provider.prepare(["query: " + r["query"].strip() for r in rows])
    results = []
    for game, project in studio["PROJECTS"].items():
        db = await SqliteTimelineStore.open(Path(project).resolve(), read_only=True)
        try:
            tls = tuple(
                [
                    await ret.load_searchable_timeline(db, rid)
                    for rid in base["groups"]["draft" + game]["ids"]
                ]
            )
        finally:
            await db.close()
        docs = ret._project_documents(tls)
        for row in rows:
            if row["game"] != game:
                continue
            q = row["query"]
            actions = ret._query_actions(q)
            positive = [
                doc.identifier for doc in docs if ret._positive_actions(doc.positive_text) & actions
            ]
            values = {}
            cache = {}
            for label in ("base", "title", "idioms", "local"):
                condition = original if label == "base" else Scoped(label)
                neg = bool(condition.search(q))
                if neg not in cache:
                    with patch.object(ret, "_NEGATIVE_QUERY_INTENT", condition):
                        result = await ret.search_timelines(
                            tls, q, mode=row["mode"], embedding_provider=provider
                        )
                    cache[neg] = dict(
                        negative=neg,
                        reason=result.abstention_reason,
                        hits=[
                            [
                                h.clip.media_id,
                                h.clip.source_range.start_us,
                                h.clip.source_range.end_us,
                            ]
                            for h in result.candidates
                        ],
                    )
                values[label] = cache[neg]
            assert values["base"]["hits"] == row["plans"]["base"], (q, row["mode"])
            results.append(
                dict(
                    game=game,
                    query=q,
                    mode=row["mode"],
                    actions=sorted(actions),
                    positive=positive,
                    documents=len(docs),
                    values=values,
                )
            )
            if values["base"] != values["local"]:
                print(
                    game,
                    q[:12],
                    row["mode"],
                    len(positive),
                    [len(x["hits"]) for x in values.values()],
                    flush=True,
                )
    controls = []
    for term in ("跳跃", "攻击", "战斗"):
        for text in (
            f"《无限暖暖》中的{term}",
            f"无意中触发{term}",
            f"{term}带来意想不到的收获",
            f"{term}，玩家不会感到枯燥",
            f"《无限暖暖》中不要{term}",
            f"没有{term}的画面",
            f"{term}，这种画面不选",
            f"不{term}，只拍走路",
            f"{term}，不会感到枯燥但不选",
            f"避免{term}",
            f"玩家无法{term}",
            f"不要无意中{term}",
        ):
            controls.append(
                dict(
                    text=text,
                    base=bool(original.search(text)),
                    local=bool(Scoped("local").search(text)),
                )
            )
    print(len(results), sum(c["local"] for c in controls))
    lib["save"](
        folder / "scope.json",
        dict(
            schemaVersion=1,
            base=lib["sha"](w / "r03.json"),
            model=base["model"],
            rows=results,
            controls=controls,
        ),
    )


if __name__ == "__main__":
    asyncio.run(main())
