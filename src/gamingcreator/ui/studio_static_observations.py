"""Read saved static observations for a Studio selection in original source time."""

import asyncio
import hashlib
import json
from collections.abc import Iterator
from contextlib import closing
from dataclasses import replace
from pathlib import Path

from gamingcreator.application.retrieval import load_searchable_timeline
from gamingcreator.application.static_observations import (
    StaticCollectionArtifact,
    build_static_collection_artifact,
    build_static_import_result,
    match_static_observations,
    verify_stored_collection,
)
from gamingcreator.application.storage import StoredTimeline
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.domain.static_observations import (
    STATIC_QUERY_SCHEMA_VERSION,
    UnsupportedStaticSchema,
)
from gamingcreator.domain.time import SourceInstant, SourceRange
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.static_generation_runtime import publish_static_import
from gamingcreator.infrastructure.static_observation_codec import (
    loads_static_package,
    loads_static_query,
)
from gamingcreator.infrastructure.static_observation_store import SqliteStaticObservationStore
from gamingcreator.infrastructure.studio_materials import removed_imports, removed_sources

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


async def load_observation_timeline(project: Path, run_id: str) -> StoredTimeline:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        return await load_searchable_timeline(store, run_id)
    finally:
        await store.close()


async def import_studio_observations(
    project: Path, run_id: str, collection_id: str, declaration: str
) -> dict[str, object]:
    try:
        package = loads_static_package(declaration.encode("utf-8"))
    except UnsupportedStaticSchema:
        raise AppError(
            "static.schema_unsupported", "不支持此观察包版本。", ExitCode.INPUT
        ) from None
    except ValueError:
        raise AppError(
            "input.static_observation", "请使用不超过 1 MiB 的有效静态观察包。", ExitCode.INPUT
        ) from None
    if package.run_id != run_id or package.collection_id != collection_id:
        raise AppError("static.scope", "观察包与所选分析或集合不符。", ExitCode.INPUT)
    timeline = await load_observation_timeline(project, run_id)
    artifact = build_static_collection_artifact(package, timeline)
    asset = timeline.run.asset
    # Loading the completed timeline already hashes the original and its evidence.
    if asset.sha256 in removed_sources(project) or any(
        run == run_id for _, run in removed_imports(project)
    ):
        raise AppError("static.removed", "请先恢复已移除的素材。", ExitCode.INPUT)
    status = await asyncio.to_thread(publish_static_import, project, artifact)
    result = build_static_import_result(artifact, status)
    return {
        key: result[key]
        for key in (
            "runId",
            "mediaId",
            "collectionId",
            "collectionSha256",
            "observationCount",
            "status",
        )
    }


def _search_collections(
    project: Path, timeline: StoredTimeline, collection_id: str, all_collections: bool
) -> Iterator[StaticCollectionArtifact]:
    run_id = timeline.run.run_id
    with closing(SqliteStaticObservationStore.open(project, read_only=True)) as store:
        if not all_collections:
            yield verify_stored_collection(store.load_collection(run_id, collection_id), timeline)
            return
        duration = timeline.run.asset.duration_us
        full = SourceRange(0, duration, duration)
        evidence_ids = tuple(
            item.evidence_id
            for item in timeline.evidence
            if isinstance(item.source_time, SourceInstant)
        )
        with closing(store.collections_for_range(run_id, full, evidence_ids)) as candidates:
            for stored in candidates:
                yield verify_stored_collection(stored, timeline)


async def search_studio_observations(
    project: Path,
    run_id: str,
    collection_id: str,
    collection_sha: str,
    conditions: object,
    *,
    all_collections: bool = False,
    page: int = 1,
) -> dict[str, object]:
    """Page by collection, then source time, independently of the selection display cap."""
    if type(all_collections) is not bool or type(page) is not int or page < 1:
        raise AppError("input.static_page", "请核对查询范围和页码。", ExitCode.INPUT)
    try:
        query = loads_static_query(
            json.dumps(
                {"schemaVersion": STATIC_QUERY_SCHEMA_VERSION, "actorAll": conditions}
            ).encode(),
            run_id=run_id,
            collection_id=collection_id,
        )
    except ValueError:
        raise AppError("static.query", "请核对静态画面条件，最多 16 项。", ExitCode.INPUT) from None
    timeline = await load_observation_timeline(project, run_id)
    offset = (page - 1) * _RESPONSE_OBSERVATIONS
    hits: list[dict[str, object]] = []
    count = 0
    anchor_valid = False
    snapshot = hashlib.sha256()
    for artifact in _search_collections(project, timeline, collection_id, all_collections):
        current = artifact.package.collection_id
        if current == collection_id:
            anchor_valid = artifact.package_sha256 == collection_sha
        snapshot.update(artifact.package_sha256.encode("ascii"))
        matches = match_static_observations(
            artifact, replace(query, collection_id=current), timeline.run.asset.duration_us
        )
        start = max(0, offset - count)
        for match in matches[start : start + _RESPONSE_OBSERVATIONS - len(hits)]:
            hit: dict[str, object] = {
                "actorId": match.actor_id,
                "sourceTimeUs": match.source_range.start_us,
                "evidenceId": match.evidence_id,
            }
            if all_collections:
                hit.update(collectionId=current, collectionSha256=artifact.package_sha256)
            hits.append(hit)
        count += len(matches)
    if not anchor_valid:
        raise AppError("static.collection", "观察集合已变化，请重新查询。", ExitCode.INPUT)
    if page > 1 and not hits:
        raise AppError("input.static_page", "此页已无记录，请重新查询。", ExitCode.INPUT)
    return {
        "runId": run_id,
        "mediaId": timeline.run.asset.media_id,
        "collectionId": collection_id,
        "collectionSha256": collection_sha,
        "allCollections": all_collections,
        "snapshot": snapshot.hexdigest(),
        "page": page,
        "hasNext": offset + len(hits) < count,
        "matchCount": count,
        "matches": hits,
    }


async def studio_static_observations(
    project: Path, run_id: str, start_us: int, end_us: int
) -> dict[str, object]:
    timeline = await load_observation_timeline(project, run_id)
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
