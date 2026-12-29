"""R02: replay R01 and seven-timeline retrieval offline, without filling a draft."""

import asyncio
import hashlib
import json
import re
import time
from collections import Counter
from dataclasses import replace
from pathlib import Path

from gamingcreator.application.providers import CancellationContext, EmbeddingRequest
from gamingcreator.application.retrieval import load_searchable_timeline, search_timelines
from gamingcreator.infrastructure.local_embeddings import LocalEmbeddingProvider
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore

W = Path(".cache/scratch/shot95")
PROJECTS = {"town": "心动小镇-下班以后-1217", "atom": "demo-phase0", "test04": "test04"}
MODES = {"C": "lexical", "D": "semantic", "E": "hybrid"}


BANK = [
    "36fdefe599124a8fa7cd1538109b12b5",
    "60c50b87973941068f376e40a44f2591",
    "a9850f040b0a4cae8fd5178079b7bc5c",
    "c65c294f044448e48131259dae8f5e0b",
    "c6d93b984f374cd4aa755ed0c81e4d73",
    "02f92a40b16b40e7b339fde88a60a4c4",
    "aa2e576c980949858ec5b6e2fa2703aa",
]


def read(p):
    return json.loads(p.read_bytes())


def parts(text):
    # Keep each action with its object. Do not strip negation or game identity.
    if re.search(r"不|没|无(?!限)|别|禁止|排除|首次|末次|第一次|最后一次", text):
        return [text]
    chunks = re.split(r"[。！？；，、：…\n,!?;:]+", text)
    clean = []
    for chunk in chunks:
        s = chunk.strip(" “”。")
        s = re.sub(
            r"^(?:你还可以|玩家可以|你可以|我们可以|还可以|你会看到|你能够|你需要|我们需要|也可以|可以|能够|比如|例如|包括|以及|然后|接下来|最后|同时|还有)+",
            "",
            s,
        )
        s = s.removesuffix("等等")
        if len(s) >= 2 and s not in clean:
            clean.append(s)
    return clean or [text]


def semantic_parts(text):
    """Rule-based spatial, coordinated and action/result spans."""
    if re.search(r"不|没|无(?!限)|别|禁止|排除|首次|末次|第一次|最后一次", text):
        return [text]
    spans = []
    for clause in parts(text):
        pieces = re.split(
            r"(?:上方|下方|边缘|旁边|附近|旁|边|里|中|上)的|附近|然后|接着|随后|并且|和|与|(?=获得|得到|解锁|完成|收竿|拾取|拍照|自拍|钓鱼)",
            clause,
        )
        pieces = [p for p in pieces if p]
        spans.extend(pieces if all(len(p) >= 2 for p in pieces) else [clause])
    return list(dict.fromkeys(spans)) or [text]


class Replay:
    """Batch immutable E5 query inputs once. Reuse verified vectors in this run only."""

    def __init__(self):
        self.engine = LocalEmbeddingProvider.from_manifest(Path.cwd())
        self.emb = {}

    async def prepare(self, texts):
        missing = tuple(dict.fromkeys(t for t in texts if t not in self.emb))
        if not missing:
            return
        result = await self.engine.embed(
            EmbeddingRequest("r02", missing, "embedding-v1"), CancellationContext("r02", 600)
        )
        if not result.output:
            raise RuntimeError(result.error)
        for key, v in zip(missing, result.output, strict=True):
            if (
                v.space != self.engine.space
                or v.text_hash != hashlib.sha256(key.encode()).hexdigest()
            ):
                raise ValueError("embedding mismatch")
            self.emb[key] = v
        self.result = result

    async def embed(self, request, context):
        context.check_cancelled()
        await self.prepare(request.texts)
        return replace(
            self.result,
            output=tuple(
                replace(self.emb[t], subject_id=f"{request.run_id}:{i}")
                for i, t in enumerate(request.texts)
            ),
        )


def merge(lists):
    order, score = {}, Counter()
    for hits in lists:
        for rank, h in enumerate(hits, 1):
            key = h["key"]
            order.setdefault(key, h)
            score[key] += 1 / (60 + rank)
    return [order[k] for k in sorted(order, key=lambda k: -score[k])[:10]]


def review(rows):
    from html import escape

    labels = dict(
        B="分句关键词",
        C="整句关键词",
        D="整句 E5",
        E="整句混合",
        F="分句混合",
        G="语义拆分",
        H="整句加拆分",
    )
    html = [
        """<!doctype html><meta charset=utf-8><title>R02 逐句复盘</title>
<style>body{background:#f4f6fa;color:#193044;font:16px/1.65 system-ui;margin:3vw}
select{width:100%;padding:12px;font:inherit}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:12px}
article{background:white;border-radius:14px;padding:16px}summary{cursor:pointer}small{color:#436985}
details{border-top:1px solid #eee;padding:6px}b{color:#066654}</style>
<h1>R02 · 逐句复盘</h1>仅供事后核对。绿色表示覆盖历史时间点，画面是否合适还需看原片。时间单位为秒。
<select onchange="document.querySelectorAll('section').forEach((s,i)=>s.hidden=i!==this.selectedIndex)">"""
    ]
    scopes = dict(
        town="心动小镇", atom="Atom", test04="混合片源", bank="七条时间线", nikkiOnly="仅暖暖"
    )
    for row in rows:
        html.append(
            f"<option>{scopes[row['scope']]} · {row['index']} {escape(row['text'])}</option>"
        )
    html.append("</select>")
    for i, row in enumerate(rows):
        html.append(
            ("<section hidden>" if i else "<section>")
            + f"<p>分句　{escape(' / '.join(row['parts']))}<br>语义拆分　{escape(' / '.join(row['spans']))}</p><main>"
        )
        for m, label in labels.items():
            hits = row["plans"][m]
            html.append(f"<article><h3>{m}　{label} · {len(hits)} 条</h3>")
            for j, h in enumerate(hits, 1):
                source = {"172e1139": "Atom", "7386828c": "暖暖"}.get(h["sha"][:8], h["sha"][:8])
                title = f"{j}. {source}　{h['start'] / 1e6:g}–{h['end'] / 1e6:g}"
                if row["ranks"].get(m) == j:
                    title = f"<b>{title} · 旧位置</b>"
                html.append(
                    ("<details open>" if j == 1 else "<details>")
                    + f"<summary>{title}</summary>{escape(' / '.join(h['facts']))}<br><small>{h['sha'][:16]}</small></details>"
                )
            html.append("</article>")
        html.append("</main></section>")
    (W / "R02.html").write_text("".join(html), encoding="utf8")


async def run():
    start = time.monotonic()
    scopes = {}
    bank = []
    cases = read(W / "cases.json")
    for name, project in PROJECTS.items():
        data = read(W / f"r01-{name}.json")
        db = await SqliteTimelineStore.open((Path("artifacts") / project).resolve(), read_only=True)
        timelines = []
        try:
            for rid, _, sha in data["sources"]:
                t = await load_searchable_timeline(db, rid)
                assert t.run.asset.sha256 == sha
                timelines.append(t)
            for rid, _ in await db.list_runs():
                if rid in BANK:
                    bank.append(await load_searchable_timeline(db, rid))
        finally:
            await db.close()
        queries = []
        for i, row in enumerate(data["trace"]):
            assert row["outcome"] == "noPhrase"
            queries.append((row["text"], i < len(data["singles"])))
        scopes[name] = (timelines, queries)
    bank.sort(key=lambda t: BANK.index(t.run.run_id))
    assert len(bank) == 7 and sum(len(t.events) for t in bank) == 284
    scopes["bank"] = (
        bank,
        [(c["text"], True) for c in cases if c["source"] in {t.run.asset.sha256 for t in bank}],
    )
    assert len(scopes["bank"][1]) == 12
    tls, qs = scopes["test04"]
    scopes["nikkiOnly"] = (
        [t for t in tls if t.run.asset.sha256.startswith("7386828cdae7220c")],
        [p for p in qs if not p[1]],
    )
    assert len(scopes["nikkiOnly"][0]) == 1 and len(scopes["nikkiOnly"][1]) == 35
    provider = Replay()
    texts = [
        "query: " + s
        for _, qs in scopes.values()
        for q, _ in qs
        for s in [q, *parts(q), *semantic_parts(q)]
    ]
    print("warming", len(set(texts)), flush=True)
    await provider.prepare(texts)
    print("queries ready", time.monotonic() - start, flush=True)
    rows = []
    for name, (tls, qs) in scopes.items():
        cache = {}

        async def search(q, mode, cache=cache, tls=tls):
            k = (q, mode)
            if k not in cache:
                r = await search_timelines(
                    tuple(tls), q, mode=MODES[mode], embedding_provider=provider, top_k=10
                )
                cache[k] = [
                    dict(
                        key=h.clip.event_id or h.clip.candidate_id,
                        sha=h.clip.media_id,
                        start=h.clip.source_range.start_us,
                        end=h.clip.source_range.end_us,
                        facts=h.clip.observable_facts,
                    )
                    for h in r.candidates
                ]
            return cache[k]

        for i, (q, short) in enumerate(qs):
            req = parts(q)
            plans = {m: await search(q, m) for m in MODES}
            for m, engine in [("B", "C"), ("F", "E")]:
                plans[m] = merge([await search(s, engine) for s in req])
            spans = semantic_parts(q)
            plans["G"] = merge([await search(s, "E") for s in spans])
            plans["H"] = merge([await search(s, "E") for s in dict.fromkeys([q, *spans])])
            c = next((c for c in cases if c["text"] == q), None) if short else None
            ranks = {}
            if c:
                ranks = {
                    m: next(
                        (
                            j
                            for j, h in enumerate(hits, 1)
                            if h["sha"] == c["source"]
                            and any(h["start"] <= t < h["end"] for t in c["times"])
                        ),
                        None,
                    )
                    for m, hits in plans.items()
                }
            rows.append(
                dict(
                    scope=name,
                    index=i + 1,
                    short=short,
                    text=q,
                    parts=req,
                    spans=spans,
                    plans=plans,
                    ranks=ranks,
                )
            )
        print(name, len(cache), round(time.monotonic() - start, 1), flush=True)
    raw = json.dumps(
        dict(
            version=1,
            rows=rows,
            model=str(provider.engine.space),
            sources={k: [t.run.run_id for t in ts] for k, (ts, _) in scopes.items()},
        ),
        ensure_ascii=False,
    ).encode()
    out = W / "r02.json"
    out.write_bytes(raw)
    review(rows)
    out.with_suffix(".json.sha256").write_text(hashlib.sha256(raw).hexdigest(), encoding="ascii")
    for kind, group in [
        ("draft", [r for r in rows if not r["short"] and r["scope"] != "nikkiOnly"]),
        ("short", [r for r in rows if r["short"] and r["scope"] != "bank"]),
        ("bank", [r for r in rows if r["scope"] == "bank"]),
        ("nikkiOnly", [r for r in rows if r["scope"] == "nikkiOnly"]),
    ]:
        for m in "BCDEFGH":
            print(
                kind,
                m,
                len(group),
                sum(bool(r["plans"][m]) for r in group),
                sum(r["ranks"].get(m) == 1 for r in group),
                sum(bool(r["ranks"].get(m)) for r in group),
            )


if __name__ == "__main__":
    asyncio.run(run())
