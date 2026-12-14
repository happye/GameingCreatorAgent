"""Measure joint retrieval on synthetic, loaded events and transcripts. No disk or inference."""

import argparse
import asyncio
import hashlib
import json
import sys
from dataclasses import replace
from pathlib import Path
from time import perf_counter

from e4_rank_equivalence import stats
from e4_vector_scale import DIM, ROOT, SPACE, Embedding, retrieval

sys.path.insert(0, str(ROOT / "tests"))
from test_retrieval import (  # noqa: E402
    META,
    ProviderResult,
    ProviderStatus,
    SourceInstant,
    SourceRange,
    TranscriptSegment,
    timeline,
)


def build(count: int):
    base = timeline()
    duration = count * 1_000_000
    stream = replace(base.run.asset.streams[0], duration_ts=duration)
    asset = replace(base.run.asset, streams=(stream,), duration_us=duration)
    evidence, events, speech = [], [], []
    for i in range(count):
        start = i * 1_000_000
        clock = SourceRange(start, start + 750_000, duration)
        image = replace(
            base.evidence[0],
            evidence_id=f"run:image:{i}",
            source_time=SourceInstant(start, duration),
        )
        evidence.append(image)
        fact = "采集宝石" if i % 173 == 0 else "角色走过草地"
        events.append(
            replace(
                base.events[0],
                event_id=f"event-{i:06d}",
                source_range=clock,
                evidence_ids=(image.evidence_id,),
                observable_facts=(f"{fact} {i}",),
                mechanic_tags=(),
            )
        )
        if i % 4 == 0:
            speech.append(TranscriptSegment(asset.media_id, clock, f"第 {i} 处提示"))
    evidence.append(replace(base.evidence[-1], source_time=SourceRange(0, duration, duration)))
    return replace(
        base,
        run=replace(base.run, asset=asset),
        evidence=tuple(evidence),
        events=tuple(events),
        transcripts=tuple(speech),
    )


class WarmVectors:
    """Fixed 384-dimensional fixture, cached exactly once; production still validates identity."""

    cached = None

    async def embed(self, request, context):
        if self.cached is None:
            positive = (1.0,) + (0.0,) * (DIM - 1)
            negative = (0.0, 1.0) + (0.0,) * (DIM - 2)
            self.cached = tuple(
                Embedding(
                    f"{request.run_id}:{i}",
                    SPACE,
                    positive if "宝石" in text else negative,
                    hashlib.sha256(text.encode()).hexdigest(),
                )
                for i, text in enumerate(request.texts)
            )
        return ProviderResult(ProviderStatus.COMPLETED, self.cached, META)


async def measure(size: int, repeats: int) -> dict:
    data = build(size)
    provider = WarmVectors()
    started = perf_counter()
    docs = retrieval._documents(data)
    prep = perf_counter() - started
    digest = hashlib.sha256(repr(docs).encode()).hexdigest()
    del docs
    timings = []
    signatures = set()
    for _ in range(repeats + 1):
        started = perf_counter()
        result = await retrieval.search_timelines((data,), "采集宝石", embedding_provider=provider)
        timings.append(perf_counter() - started)
        signatures.add(hashlib.sha256(repr(result.candidates).encode()).hexdigest())
    if len(signatures) != 1 or not result.candidates:
        raise AssertionError("unstable or empty result")
    return {
        "events": size,
        "transcripts": len(data.transcripts),
        "docsSha256": digest,
        "hitsSha256": signatures.pop(),
        "hits": len(result.candidates),
        "firstProjectionMs": round(prep * 1000, 3),
        "firstHybridMs": round(timings[0] * 1000, 3),
        "warmHybrid": stats(timings[1:]),
        "repeats": repeats,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sizes", default="1000,20000")
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.repeats < 1:
        parser.error("repeats must be positive")
    rows = []
    for size in args.sizes.split(","):
        if not 1 <= int(size) <= 100000:
            parser.error("size must be between 1 and 100000")
        row = asyncio.run(measure(int(size), args.repeats))
        rows.append(row)
        print(json.dumps(row), flush=True)
    if args.output:
        args.output.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
