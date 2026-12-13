"""Local retrieval runtime shared by the CLI and Studio."""

import json
import os
from collections.abc import Callable, Sequence
from dataclasses import asdict
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path
from time import perf_counter
from typing import cast
from uuid import uuid4

from gamingcreator.application.detail_query import loads_constraint
from gamingcreator.application.observation_text import (
    FACTS_PROJECTION_VERSION,
    clean_observation_text,
    display_facts,
)
from gamingcreator.application.project_detail_query import match_project_details
from gamingcreator.application.retrieval import (
    ProjectSearchResult,
    RetrievalMode,
    SearchResult,
    assert_project_search_document_contract,
    assert_run_search_document_contract,
    load_searchable_timeline,
    refuse_unsearchable_run,
    search_timeline,
    search_timelines,
)
from gamingcreator.application.search_detail_query import match_search_details, search_run_ids
from gamingcreator.application.storage import RunStatus, StoredTimeline
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.detail_query_sidecar import (
    match_refinement,
    read_saved_detail_corpus,
    refinement_identity_for_profile,
)
from gamingcreator.infrastructure.local_embeddings import LocalEmbeddingProvider
from gamingcreator.infrastructure.project_search_files import (
    read_project_search,
    write_project_search,
)
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.studio_passages import PassageCache, StudioEmbeddings

_STUDIO_PASSAGES = PassageCache()


def _timecode(microseconds: int) -> str:
    milliseconds = microseconds // 1000
    seconds, ms = divmod(milliseconds, 1000)
    minutes, seconds = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{ms:03d}"


def run_search_document(
    result: SearchResult,
    elapsed_ms: int,
    event_uncertainty: dict[str, str | None] | None = None,
) -> dict[str, object]:
    doubts = event_uncertainty or {}
    document = {
        "schemaVersion": 1,
        "runId": result.run_id,
        "query": result.query,
        "mode": result.mode,
        "retrievalVersion": result.retrieval_version,
        "factsProjectionVersion": FACTS_PROJECTION_VERSION,
        "minSimilarity": result.min_similarity,
        "minSemanticMargin": result.min_semantic_margin,
        "abstentionReason": result.abstention_reason,
        "elapsedMs": elapsed_ms,
        "scoreIsProbability": result.score_is_probability,
        "embedding": json.loads(json.dumps(asdict(result.embedding_metadata), default=str))
        if result.embedding_metadata
        else None,
        "candidates": [
            {
                "rank": rank,
                "candidateId": item.candidate_id,
                "eventId": item.event_id,
                "mediaId": item.media_id,
                "startUs": item.source_range.start_us,
                "endUs": item.source_range.end_us,
                "startTimecode": _timecode(item.source_range.start_us),
                "endTimecode": _timecode(item.source_range.end_us),
                "score": item.score,
                "scoreKind": item.score_kind,
                "evidenceIds": list(item.evidence_ids),
                "observableFacts": list(item.observable_facts),
                "displayFacts": list(display_facts(item.observable_facts)),
                "uncertainty": doubts.get(item.event_id or ""),
                "displayUncertainty": clean_observation_text(doubts.get(item.event_id or "") or "")
                or None,
                "why": item.why,
                "lexicalEvidence": item.lexical_evidence,
            }
            for rank, item in enumerate(result.candidates, 1)
        ],
    }
    assert_run_search_document_contract(document)
    return document


def json_text(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, indent=2, default=str)


def write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + "." + uuid4().hex + ".tmp")
    try:
        temporary.write_text(json_text(value), encoding="utf-8")
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def require_project(project: Path) -> None:
    if not (project / "timeline.sqlite3").is_file():
        raise AppError("input.project", "找不到已分析的项目数据库。", ExitCode.INPUT)


def _file_identities(timeline: StoredTimeline) -> tuple[tuple[int, int, int], ...] | None:
    """Stat identities of a verified timeline's source and evidence; None if any is gone."""
    paths = (timeline.run.asset.source_path, *(item.artifact_path for item in timeline.evidence))
    try:
        return tuple(
            (status.st_ino, status.st_size, status.st_mtime_ns)
            for status in (os.stat(path) for path in paths)
        )
    except OSError:
        return None


async def execute_search(
    project: Path,
    run_id: str,
    query: str,
    repository: Path,
    *,
    top_k: int = 10,
    mode: RetrievalMode = "hybrid",
    min_similarity: float = 0.80,
    verified_timeline: StoredTimeline | None = None,
) -> dict[str, object]:
    require_project(project)
    store = await SqliteTimelineStore.open(project)
    try:
        # The workbench passes the Completed timeline it fully verified moments ago in the
        # same request; reuse it only if the run record is still identical, otherwise load
        # and re-verify every byte as before (TD005: no second full hash per search).
        current = await store.load_run(run_id) if verified_timeline is not None else None
        if (
            verified_timeline is not None
            and current == verified_timeline.run
            and current.status == RunStatus.COMPLETED
        ):
            refuse_unsearchable_run(current)
            timeline = verified_timeline
        else:
            timeline = await load_searchable_timeline(store, run_id)
        verified_files = _file_identities(timeline)
        provider = LocalEmbeddingProvider.from_manifest(repository) if mode != "lexical" else None
        started = perf_counter()
        result = await search_timeline(
            timeline,
            query,
            top_k=top_k,
            mode=mode,
            embedding_provider=provider,
            min_similarity=min_similarity,
        )
        document = run_search_document(
            result,
            round((perf_counter() - started) * 1000),
            {event.event_id: event.uncertainty for event in timeline.events},
        )
        document["retrievalId"] = await store.persist_search(
            result,
            document,
            elapsed_ms=cast(int, document["elapsedMs"]),
            top_k=top_k,
            embedding_space=provider.space if provider else None,
            # Either loaded and fully verified above, or reused after the caller's full
            # verification in this request with an identical run record. A file whose
            # identity changed while the search ran gets the full hash again.
            timeline_verified=verified_files is not None
            and _file_identities(timeline) == verified_files,
        )
        write_json(project / "runs" / run_id / "searches" / (uuid4().hex + ".json"), document)
        return document
    finally:
        await store.close()


def _validate_project_search(
    run_ids: Sequence[str],
    query: str,
    top_k: int,
    mode: RetrievalMode,
    min_similarity: float,
) -> None:
    if (
        not 1 <= len(run_ids) <= 100
        or any(
            type(identifier) is not str or not identifier.strip() or len(identifier) > 256
            for identifier in run_ids
        )
        or len(set(run_ids)) != len(run_ids)
        or type(query) is not str
        or not query.strip()
        or len(query) > 4096
        or type(top_k) is not int
        or not 1 <= top_k <= 100
        or mode not in ("lexical", "semantic", "hybrid")
        or type(min_similarity) not in (int, float)
        or not isfinite(min_similarity)
        or not -1 <= min_similarity <= 1
    ):
        raise AppError(
            "input.project_search", "请选择不同任务、有效查询和检索参数。", ExitCode.INPUT
        )


def _joint_candidate_rows(
    timelines: tuple[StoredTimeline, ...], result: ProjectSearchResult, mode: RetrievalMode
) -> dict[str, dict[str, object]]:
    details: dict[str, dict[str, object]] = {}
    for timeline in timelines:
        # Rows are rendered through the run document contract, which requires the
        # joint search's embedding identity for hybrid/semantic modes.
        subset = SearchResult(
            timeline.run.run_id,
            result.query,
            mode,
            tuple(item.clip for item in result.candidates if item.run_id == timeline.run.run_id),
            result.embedding_metadata,
            min_similarity=result.min_similarity,
            min_semantic_margin=result.min_semantic_margin,
        )
        rows = cast(
            list[dict[str, object]],
            run_search_document(
                subset, 0, {event.event_id: event.uncertainty for event in timeline.events}
            )["candidates"],
        )
        details.update((cast(str, row["candidateId"]), row) for row in rows)
    return details


def _project_search_document(
    project: Path,
    result: ProjectSearchResult,
    details: dict[str, dict[str, object]],
    top_k: int,
    started_at: str,
    began: float,
    validation_ms: int,
) -> dict[str, object]:
    sources = [
        {
            "runId": run.run_id,
            "mediaId": run.asset.media_id,
            "sourceName": run.asset.source_path.name,
            "sourcePath": str(run.asset.source_path),
            "sourceSha256": run.asset.sha256,
            "durationUs": run.asset.duration_us,
            "configHash": run.config_hash,
            "pipelineVersion": run.configuration.pipeline_version,
            "pipelineHash": run.configuration.pipeline_hash,
            "analysisConfiguration": asdict(run.configuration.analysis),
        }
        for run in result.sources
    ]
    source_by_run = {cast(str, source["runId"]): source for source in sources}
    search_id = uuid4().hex
    document: dict[str, object] = {
        "schemaVersion": "project-search-v1",
        "searchId": search_id,
        "scopeId": result.scope_id,
        "query": result.query,
        "mode": result.mode,
        "topK": top_k,
        "retrievalVersion": result.retrieval_version,
        "factsProjectionVersion": FACTS_PROJECTION_VERSION,
        "minSimilarity": result.min_similarity,
        "minSemanticMargin": result.min_semantic_margin,
        "abstentionReason": result.abstention_reason,
        "startedAt": started_at,
        "elapsedMs": round((perf_counter() - began) * 1000),
        "sourceValidationMs": validation_ms,
        "scoreIsProbability": result.score_is_probability,
        "qualityGate": None,
        "modelAnalysisCalls": 0,
        "newReservations": 0,
        "embedding": json.loads(json.dumps(asdict(result.embedding_metadata), default=str))
        if result.embedding_metadata
        else None,
        "sources": sources,
        "candidates": [
            details[item.clip.candidate_id]
            | {
                "rank": rank,
                "runId": item.run_id,
                "sourceName": source_by_run[item.run_id]["sourceName"],
                "sourceSha256": source_by_run[item.run_id]["sourceSha256"],
            }
            for rank, item in enumerate(result.candidates, 1)
        ],
        "recordPath": str(project / "project-searches" / search_id / "result.json"),
    }
    return document


async def execute_project_search(
    project: Path,
    run_ids: Sequence[str],
    query: str,
    repository: Path,
    *,
    top_k: int = 10,
    mode: RetrievalMode = "hybrid",
    min_similarity: float = 0.80,
    detail_profile: str | None = None,
    on_ranked: Callable[[tuple[StoredTimeline, ...], ProjectSearchResult], None] | None = None,
) -> dict[str, object]:
    _validate_project_search(run_ids, query, top_k, mode, min_similarity)
    project = project.resolve()
    if detail_profile is not None:
        refinement_identity_for_profile(detail_profile)
    require_project(project)
    started_at = datetime.now(UTC).isoformat()
    began = perf_counter()
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        loaded = []
        verified = {}
        for identifier in sorted(run_ids):
            timeline = await load_searchable_timeline(store, identifier)
            loaded.append(timeline)
            if on_ranked is not None:
                verified[identifier] = _file_identities(timeline)
        timelines = tuple(loaded)
        if len({timeline.run.asset.sha256 for timeline in timelines}) != len(timelines) or len(
            {timeline.run.asset.media_id for timeline in timelines}
        ) != len(timelines):
            raise AppError("retrieval.scope", "同一原录像请只选择一个分析版本。", ExitCode.INPUT)
        validation_ms = round((perf_counter() - began) * 1000)
        corpus = (
            read_saved_detail_corpus(project, timelines, detail_profile)
            if detail_profile is not None
            else None
        )
        provider = LocalEmbeddingProvider.from_manifest(repository) if mode != "lexical" else None
        result = await search_timelines(
            timelines,
            query,
            top_k=top_k,
            mode=mode,
            embedding_provider=(
                StudioEmbeddings(provider, project, _STUDIO_PASSAGES)
                if on_ranked is not None and isinstance(provider, LocalEmbeddingProvider)
                else provider
            ),
            min_similarity=min_similarity,
            supplement=corpus.supplement if corpus is not None else None,
        )
        details = _joint_candidate_rows(timelines, result, mode)
        document = _project_search_document(
            project, result, details, top_k, started_at, began, validation_ms
        )
        if corpus is not None:
            document["detailRetrieval"] = corpus.manifest
            semantic_facets = dict(result.semantic_detail_matches)
            lexical_facets = dict(result.lexical_detail_matches)
            for row in cast(list[dict[str, object]], document["candidates"]):
                row["detailSearchEvidence"] = corpus.evidence.get(cast(str, row["candidateId"]))
                row["semanticDetailFacetId"] = semantic_facets.get(cast(str, row["candidateId"]))
                row["lexicalDetailFacetId"] = lexical_facets.get(cast(str, row["candidateId"]))
        assert_project_search_document_contract(document)
        write_project_search(project, document)
        if on_ranked is not None:
            # Keep the original ranking, but never enable a stale preview or basket entry.
            matched = {item.run_id for item in result.candidates}
            current = []
            for timeline in timelines:
                identifier = timeline.run.run_id
                if (
                    identifier in matched
                    and verified[identifier] is not None
                    and await store.load_run(identifier) == timeline.run
                    and _file_identities(timeline) == verified[identifier]
                ):
                    current.append(timeline)
            on_ranked(tuple(current), result)
        return document
    finally:
        await store.close()


async def _require_saved_detail_corpus(
    project: Path, store: SqliteTimelineStore, document: dict[str, object]
) -> None:
    indexed_manifest = document["detailRetrieval"]
    if (
        type(indexed_manifest) is not dict
        or type(indexed_manifest.get("profile")) is not str
        or type(indexed_manifest.get("version")) is not str
        or indexed_manifest.get("version")
        not in {"saved-detail-text-v1", "saved-detail-text-v2", "saved-detail-text-v3"}
    ):
        raise AppError("retrieval.detail_snapshot", "原细节语料身份无效。", ExitCode.STORAGE)
    timelines = tuple(
        [
            await load_searchable_timeline(store, identifier)
            for identifier in search_run_ids(document)
        ]
    )
    corpus = read_saved_detail_corpus(
        project,
        timelines,
        indexed_manifest["profile"],
        version=indexed_manifest["version"],
    )
    allowed_facets = {(row.candidate_id, row.facet_id) for row in corpus.supplement.semantic_facets}
    if indexed_manifest != corpus.manifest or any(
        row.get("detailSearchEvidence") != corpus.evidence.get(cast(str, row.get("candidateId")))
        or any(
            row.get(field) is not None
            and (
                type(row.get(field)) is not str
                or type(row.get("candidateId")) is not str
                or (row.get("candidateId"), row.get(field)) not in allowed_facets
            )
            for field in ("semanticDetailFacetId", "lexicalDetailFacetId")
        )
        for row in cast(list[dict[str, object]], document["candidates"])
    ):
        raise AppError(
            "retrieval.detail_snapshot",
            "原检索细节语料已变化，请重新搜索，不给旧排名借用新依据。",
            ExitCode.STORAGE,
        )


async def execute_search_detail_match(
    project: Path,
    search_id: str,
    search_sha256: str,
    manifest: str,
    *,
    profile: str,
) -> dict[str, object]:
    require_project(project)
    try:
        constraint = loads_constraint(manifest)
    except ValueError:
        raise AppError("input.detail_query", "复合条件格式或词表无效。", ExitCode.INPUT) from None
    document = read_project_search(project, search_id)
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        if "detailRetrieval" in document:
            await _require_saved_detail_corpus(project, store, document)
        return await match_search_details(
            store,
            document,
            search_sha256,
            constraint,
            profile,
            lambda timeline, event_id, query: match_refinement(
                project,
                timeline,
                event_id,
                query,
                profile=profile,
                save=False,
            ),
        )
    finally:
        await store.close()


async def execute_project_detail_match(
    project: Path,
    run_ids: Sequence[str],
    manifest: str,
    *,
    profile: str,
    limit: int = 20,
    offset: int = 0,
    status: str = "all",
    snapshot: str | None = None,
) -> dict[str, object]:
    require_project(project)
    try:
        constraint = loads_constraint(manifest)
    except ValueError:
        raise AppError("input.detail_query", "复合条件格式或词表无效。", ExitCode.INPUT) from None
    refinement_identity_for_profile(profile)
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        return await match_project_details(
            store,
            run_ids,
            constraint,
            profile,
            lambda timeline, event_id, query: match_refinement(
                project, timeline, event_id, query, profile=profile, save=False
            ),
            limit=limit,
            offset=offset,
            status=status,
            expected_snapshot=snapshot,
        )
    finally:
        await store.close()
