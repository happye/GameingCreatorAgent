"""R03. Separate same-game search from event coverage and text ablations."""

import asyncio
import hashlib
import json
import runpy
from dataclasses import replace
from pathlib import Path

from gamingcreator.application.retrieval import (
    CandidateText,
    RetrievalSupplement,
    candidate_sources,
    load_searchable_timeline,
    search_timelines,
)
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore

r2 = runpy.run_path(str(Path(__file__).with_name("compare-shot-recall.py")))
W = r2["W"]
# Exploratory query vocabulary. Require a matching phrase in the same game's
# stored descriptions. No facts are written to an event.
WORDS = {
    "town": {"码头": "木栈桥", "钓鱼": "持竿", "收竿": "收线", "自拍": "手机"},
    "atom": {"爱心": "心形", "小球": "球状物体", "平台": "圆形平台"},
    "nikki": {"奇想星": "星形图标", "钓鱼": "钓竿", "岩缝": "岩石"},
}


def verified(path):
    raw = path.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == Path(str(path) + ".sha256").read_text().strip()
    return json.loads(raw)


def supplement(tls, ocr):
    rows = []
    for t in tls:
        for e in candidate_sources(t):
            if not e.event_id:
                continue
            lines = tuple(
                dict.fromkeys(
                    line
                    for time, line in ocr.get(t.run.asset.sha256, [])
                    if e.source_range.start_us <= time < e.source_range.end_us
                )
            )
            if lines:
                rows.append(CandidateText(e.candidate_id, lines))
    return (
        RetrievalSupplement(hashlib.sha256(repr(rows).encode()).hexdigest(), tuple(rows))
        if rows
        else None
    )


def rank(hits, c):
    return next(
        (
            i
            for i, (sha, start, end) in enumerate(hits, 1)
            if sha == c["source"] and any(start <= t < end for t in c["times"])
        ),
        None,
    )


async def main():
    base = verified(W / "r02.json")
    sources = base["sources"]
    games = {"town": r2["BANK"][:4], "atom": r2["BANK"][4:6], "nikki": sources["nikkiOnly"]}
    tls = {}
    for project in r2["PROJECTS"].values():
        db = await SqliteTimelineStore.open((Path("artifacts") / project).resolve(), read_only=True)
        try:
            for rid, _ in await db.list_runs():
                if rid in {i for ids in sources.values() for i in ids}:
                    tls[rid] = await load_searchable_timeline(db, rid)
        finally:
            await db.close()
    ocr = {}
    for p in sorted(Path(".cache/workspace/frame-text").rglob("*.v2.json")):
        d = verified(p)
        ocr.setdefault(d["sourceSha256"], []).extend(
            (f["timeUs"], line["text"])
            for f in d["frames"]
            for line in f["lines"]
            if line["likelyText"]
        )
    cases = {c["text"]: c for c in r2["read"](W / "cases.json")}
    provider = r2["Replay"]()
    rows = []
    evidence = {}
    groups = {}
    for kind in ("bank", "draft"):
        for game, ids in games.items():
            scope = game if game != "nikki" else "nikkiOnly"
            timelines = tuple(tls[i] for i in (ids if kind == "bank" else sources[scope]))
            shas = {t.run.asset.sha256 for t in timelines}
            selected = [
                x
                for x in base["rows"]
                if (
                    x["scope"] == "bank" and cases[x["text"]]["source"] in shas
                    if kind == "bank"
                    else x["scope"] == scope and not x["short"]
                )
            ]
            terms = {
                key: dict(
                    term=v,
                    event=next(
                        e.event_id
                        for t in timelines
                        for e in t.events
                        if v in "".join(e.observable_facts)
                    ),
                )
                for key, v in WORDS[game].items()
                if any(v in "".join(e.observable_facts) for t in timelines for e in t.events)
            }
            extra = supplement(timelines, ocr)
            quiet = tuple(replace(t, transcripts=()) for t in timelines)
            speech = sum(len(t.transcripts) for t in timelines)
            groups[kind + game] = dict(
                ids=[t.run.run_id for t in timelines],
                terms=terms,
                ocr=len(extra.candidates) if extra else 0,
                speech=speech,
            )
            print(
                kind,
                game,
                len(selected),
                speech,
                groups[kind + game]["ocr"],
                list(terms),
                flush=True,
            )
            pairs = []
            for x in selected:
                q = x["text"]
                pairs.append((q, " ".join([q, *[d["term"] for k, d in terms.items() if k in q]])))
            await provider.prepare(["query: " + z for pair in pairs for z in pair])
            for q, expanded in pairs:
                c = cases[q] if kind == "bank" else None
                if c:
                    evidence[q] = [
                        dict(
                            id=e.event_id,
                            start=e.source_range.start_us,
                            end=e.source_range.end_us,
                            facts=e.observable_facts,
                        )
                        for t in timelines
                        if t.run.asset.sha256 == c["source"]
                        for e in t.events
                        if any(
                            e.source_range.start_us <= i < e.source_range.end_us for i in c["times"]
                        )
                    ]
                for mode in ("semantic", "hybrid"):
                    plans = {}
                    for label, ts, query, supp in [
                        ("base", timelines, q, None),
                        ("noSpeech", quiet, q, None),
                        ("ocr", timelines, q, extra),
                        ("expand", timelines, expanded, None),
                        ("all", timelines, expanded, extra),
                    ]:
                        if (
                            label == "noSpeech"
                            and not speech
                            or label == "ocr"
                            and not extra
                            or label == "expand"
                            and q == expanded
                        ):
                            plans[label] = plans["base"]
                            continue
                        if label == "all" and (not extra or q == expanded):
                            plans[label] = plans["expand" if not extra else "ocr"]
                            continue
                        result = await search_timelines(
                            ts, query, mode=mode, embedding_provider=provider, supplement=supp
                        )
                        plans[label] = [
                            (
                                h.clip.media_id,
                                h.clip.source_range.start_us,
                                h.clip.source_range.end_us,
                            )
                            for h in result.candidates
                        ]
                    rows.append(
                        dict(
                            kind=kind,
                            game=game,
                            query=q,
                            expanded=expanded,
                            mode=mode,
                            plans=plans,
                            ranks={k: rank(v, c) for k, v in plans.items()} if c else {},
                        )
                    )
    assert len(rows) == 196
    raw = json.dumps(
        dict(
            version=1, groups=groups, evidence=evidence, rows=rows, model=str(provider.engine.space)
        ),
        ensure_ascii=False,
    ).encode()
    (W / "r03.json").write_bytes(raw)
    (W / "r03.json.sha256").write_text(hashlib.sha256(raw).hexdigest(), encoding="ascii")
    for mode in ("semantic", "hybrid"):
        bank = [x for x in rows if x["kind"] == "bank" and x["mode"] == mode]
        draft = [x for x in rows if x["kind"] == "draft" and x["mode"] == mode]
        for m in plans:
            print(
                mode,
                m,
                sum(x["ranks"][m] == 1 for x in bank),
                sum(bool(x["ranks"][m]) for x in bank),
                sum(bool(x["plans"][m]) for x in draft),
                sum(x["plans"][m][:1] != x["plans"]["base"][:1] for x in draft),
            )


if __name__ == "__main__":
    asyncio.run(main())
