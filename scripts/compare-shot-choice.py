"""S01: score fixed R03 candidates using only stored visible facts. No model calls."""

import asyncio
import hashlib
import json
import re
import runpy
from collections import Counter, defaultdict
from pathlib import Path

from gamingcreator.application.retrieval import (
    _positive_actions,
    _query_actions,
    candidate_sources,
    load_searchable_timeline,
)
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore

W = Path(".cache/scratch/shot95")
OBS = W.parent / "observations"
TERMS = {
    "钓鱼": ("钓鱼", "钓竿", "垂钓", "鱼线", "钓线"),
    "收竿": ("收竿", "收杆", "收线", "提竿", "拉起鱼竿"),
    "自拍": ("自拍", "对着自己拍照"),
    "拍照": ("拍照", "快门", "自拍", "拍摄"),
    "获得": ("获得", "入手", "拾取", "奖励到账", "收获"),
    "采集": ("收集", "摘下", "采集", "拾取"),
    "烹饪": ("烹饪", "炒菜", "做饭", "翻炒"),
    "捕虫": ("捕虫", "捕捉昆虫", "挥动捕虫网"),
    "闪避": ("闪避", "躲开", "躲避"),
    "换装": ("换装", "更换服装", "换上"),
    "飞行": ("飞行", "飞翔", "空中飞"),
    "建造": ("建造", "搭建", "放置建筑"),
}
NEG = re.compile(
    r"没有|未见|未能|未出现|未显示|未观察|无法确认|不含|并未|并非|禁止|不要|看不清|未发生"
)


def read(p):
    return json.loads(p.read_bytes())


def sha(b):
    return hashlib.sha256(b).hexdigest()


def tokens(s):
    return {a[i : i + 2] for a in re.findall(r"[一-鿿A-Za-z0-9]+", s) for i in range(len(a) - 1)}


def assess(q, facts):
    needs = _query_actions(q) | {k for k in TERMS if k in q}
    clauses = [c for f in facts for c in re.split("[，。；！]", f) if c]
    positive = "。".join(c for c in clauses if not NEG.search(c))
    matched = _positive_actions(positive) | {
        k for k, words in TERMS.items() if any(t in positive for t in words)
    }
    overlap = tokens(q) & tokens(positive)
    return dict(
        required=sorted(needs),
        missing=sorted(needs - matched),
        overlap=sorted(overlap),
        hold=bool(NEG.search(q) or not needs or not overlap),
    )


def choose(checks):
    if not checks:
        return None
    return next((i for i, c in enumerate(checks, 1) if not c["hold"] and not c["missing"]), 1)


def grounded(q, checks):
    # Exploratory guard after the first replay. A generic verb alone cannot
    # justify switching. Keep the first candidate when the evidence is weak.
    if not checks:
        return None
    if NEG.search(q) or re.search("不是|不想|不能|不需要|别再|不会|并不", q):
        return 1
    for i, c in enumerate(checks, 1):
        if not c["required"]:
            return 1
        positive = "。".join(
            part for f in c["facts"] for part in re.split("[，。；！]", f) if not NEG.search(part)
        )
        anchors = [
            s
            for s in c["overlap"]
            if s not in TERMS
            and not _query_actions(s)
            and s not in {"不同", "的高", "角色", "可以", "游戏", "玩家", "我们", "通过", "一个"}
        ]
        if "码头" in q and "栈桥" in positive:
            anchors.append("栈桥")
        if not anchors or c["missing"]:
            continue
        if "收竿" in q and not re.search("收[竿杆]|提[竿杆]|鱼.{0,6}出水面|持鱼", positive):
            continue
        if "获得" in q and not re.search("获得|入手|拾取", positive):
            continue
        return i
    return 1


def legacy():
    p = W / "deepseek-review"
    raw = (OBS / "retrieval95-dev-1.json").read_bytes()
    assert sha(raw) == "47fdff02470d4765b712cb5bc7e930431a4aafd9ec590422058206913e843b84"
    data = json.loads(raw)
    scope = read(p / "scope.json")["review"]
    assert scope == data["review"] and len(scope) == 47
    votes = {}
    for arm in ("one", "fixed", "reverse"):
        files = sorted(p.glob(arm + "-*.finish.json"))
        assert len(files) == (47 if arm == "one" else 12)
        answers = {}
        for f in files:
            a = read(f)["answers"]
            assert not a.keys() & answers.keys()
            answers.update(a)
        assert len(answers) == 47
        votes[arm] = answers
    rows = []
    for i, (game, arm, j, frames) in enumerate(scope, 1):
        row = read(OBS / f"{arm}-{game}-plan.json")["rows"][j - 1]
        c = row["choice"]["clip"]
        src = [x for x in data["plans"] if x[0] == game][j - 1]
        assert src[1] == sha(row["text"].encode()) and src[2 if arm == "black22" else 3] == c
        mf = (
            Path(read(OBS / f"{game}-vectors.json")["project"])
            / "runs"
            / c["runId"]
            / "media/media-manifest.json"
        )
        m = read(mf)
        assert m["media"]["sha256"] == c["sourceSha256"]
        index = {f["sourceUs"]: f for f in m["images"]}
        for us, h in frames:
            assert c["startUs"] <= us < c["endUs"] and index[us]["sha256"] == h == sha(
                (mf.parent / index[us]["path"]).read_bytes()
            )
        key = f"S{i:02}"
        rows.append(
            dict(
                id=key,
                game=game,
                arm=arm,
                text=row["text"],
                clip=c,
                frames=frames,
                votes={k: v[key] for k, v in votes.items()},
            )
        )
    assert sum(len(r["frames"]) for r in rows) == 124
    for k, v in votes.items():
        print(k, Counter(v.values()))
    print(
        "fixed vs reversed",
        sum(r["votes"]["fixed"] != r["votes"]["reverse"] for r in rows),
        "unanimous",
        sum(len(set(r["votes"].values())) == 1 for r in rows),
    )
    return rows


async def main():
    old = legacy()
    r3 = runpy.run_path(str(Path(__file__).with_name("compare-shot-text.py")))
    base = r3["verified"](W / "r03.json")
    ids = {i for g in base["groups"].values() for i in g["ids"]}
    facts = defaultdict(list)
    for project in r3["r2"]["PROJECTS"].values():
        db = await SqliteTimelineStore.open((Path("artifacts") / project).resolve(), read_only=True)
        try:
            for rid, _ in await db.list_runs():
                if rid not in ids:
                    continue
                t = await load_searchable_timeline(db, rid)
                for e in candidate_sources(t):
                    facts[
                        rid, t.run.asset.sha256, e.source_range.start_us, e.source_range.end_us
                    ].append((e.event_id, e.observable_facts))
        finally:
            await db.close()
    rows = []
    for x in base["rows"]:
        scope = base["groups"][x["kind"] + x["game"]]["ids"]
        checks = []
        for sha256, start, end in x["plans"]["base"]:
            sources = [item for rid in scope for item in facts[rid, sha256, start, end]]
            assert sources
            visible = sources[0][1] if len(sources) == 1 and sources[0][0] else ()
            checks.append(
                dict(
                    source=sha256,
                    start=start,
                    end=end,
                    facts=visible,
                    **assess(x["query"], visible),
                )
            )
        pick = choose(checks)
        rows.append(
            dict(
                kind=x["kind"],
                mode=x["mode"],
                game=x["game"],
                query=x["query"],
                checks=checks,
                pick=pick,
                guarded=grounded(x["query"], checks),
                review=[i for i, c in enumerate(checks, 1) if c["missing"] or c["hold"]][:3],
            )
        )
    for mode in ("semantic", "hybrid"):
        for kind in ("bank", "draft"):
            pairs = [
                (r, x)
                for r, x in zip(rows, base["rows"], strict=True)
                if r["mode"] == mode and r["kind"] == kind
            ]
            print(
                mode,
                kind,
                len(pairs),
                sum(bool(r["checks"]) for r, x in pairs),
                sum(bool(r["checks"] and r["checks"][0]["required"]) for r, x in pairs),
                sum(bool(r["checks"] and r["checks"][0]["missing"]) for r, x in pairs),
                sum((r["pick"] or 0) > 1 for r, x in pairs),
                sum(r["pick"] == x["ranks"].get("base") and bool(r["pick"]) for r, x in pairs),
                sum(len(r["review"]) for r, x in pairs),
            )
    raw = json.dumps(
        dict(version=1, input=sha((W / "r03.json").read_bytes()), rows=rows, legacy=old),
        ensure_ascii=False,
    ).encode()
    (W / "s01-guard.json").write_bytes(raw)
    (W / "s01-guard.json.sha256").write_text(sha(raw), encoding="ascii")


if __name__ == "__main__":
    asyncio.run(main())
