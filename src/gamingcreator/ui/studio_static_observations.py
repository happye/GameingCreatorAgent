"""Read saved static observations for a Studio selection in original source time."""

import asyncio
import json
from contextlib import closing
from pathlib import Path

from gamingcreator.application.retrieval import load_searchable_timeline
from gamingcreator.application.static_observations import (
    StaticCollectionArtifact,
    verify_stored_collection,
)
from gamingcreator.application.storage import StoredTimeline
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.domain.time import SourceInstant, SourceRange
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.static_observation_store import SqliteStaticObservationStore

_RESPONSE_OBSERVATIONS = 64
_COLLECTIONS_JSON_BYTES = 180_000


def _collection_header(artifact: StaticCollectionArtifact) -> dict[str, object]:
    provenance = artifact.package.provenance
    return {
        "collectionId": artifact.package.collection_id,
        "collectionSha256": artifact.package_sha256,
        # Imported payload versions alone do not prove which model produced them.
        "model": None,
        "provenance": {
            "sourcePayloadVersion": provenance.source_payload_version,
            "sourcePayloadSha256": provenance.source_payload_sha256,
        },
    }


def _saved_collections(
    project: Path, timeline: StoredTimeline, selection: SourceRange
) -> tuple[list[dict[str, object]], bool]:
    try:
        store = SqliteStaticObservationStore.open(project, read_only=True)
    except AppError as error:
        if error.code == "static.store_missing":
            return [], False
        raise
    start_us, end_us = selection.start_us, selection.end_us
    evidence_ids = tuple(
        evidence.evidence_id
        for evidence in timeline.evidence
        if isinstance(evidence.source_time, SourceInstant)
        and start_us <= evidence.source_time.time_us < end_us
    )
    collections: list[dict[str, object]] = []
    remaining_count = _RESPONSE_OBSERVATIONS
    remaining_bytes = _COLLECTIONS_JSON_BYTES
    with (
        closing(store),
        closing(
            store.collections_for_range(timeline.run.run_id, selection, evidence_ids)
        ) as candidates,
    ):
        for stored in candidates:
            artifact = verify_stored_collection(stored, timeline)
            header = _collection_header(artifact)
            remaining_bytes -= len(json.dumps(header)) + 24
            observations: list[dict[str, object]] = []
            for record in sorted(
                artifact.records, key=lambda row: (row.source_time_us, row.observation_id)
            ):
                if not start_us <= record.source_time_us < end_us:
                    continue
                document = dict(
                    json.loads(record.observation_json),
                    observationId=record.observation_id,
                    sourceTimeUs=record.source_time_us,
                )
                remaining_bytes -= len(json.dumps(document)) + 2
                if remaining_count == 0 or remaining_bytes < 0:
                    if observations:
                        collections.append({**header, "observations": observations})
                    return collections, True
                observations.append(document)
                remaining_count -= 1
            if observations:
                collections.append({**header, "observations": observations})
    return collections, False


async def studio_static_observations(
    project: Path, run_id: str, start_us: int, end_us: int
) -> dict[str, object]:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        timeline = await load_searchable_timeline(store, run_id)
    finally:
        await store.close()
    asset = timeline.run.asset
    try:
        selection = SourceRange(start_us, end_us, asset.duration_us)
    except ValueError:
        raise AppError("input.static_range", "选段必须在原片时钟范围内。", ExitCode.INPUT) from None
    collections, truncated = await asyncio.to_thread(
        _saved_collections, project, timeline, selection
    )
    return {
        "runId": run_id,
        "mediaId": asset.media_id,
        "startUs": selection.start_us,
        "endUs": selection.end_us,
        "collections": collections,
        "truncated": truncated,
    }
