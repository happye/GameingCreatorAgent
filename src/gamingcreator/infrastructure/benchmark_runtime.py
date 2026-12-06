"""Shared local preparation, binding, and ranking for benchmark workflows."""

import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import cast

from gamingcreator.application.benchmark import (
    BenchmarkHit,
    BenchmarkManifest,
    BenchmarkMedia,
    BenchmarkQuery,
    JsonValue,
    loads_manifest,
    run_benchmark,
)
from gamingcreator.application.benchmark_analysis_costs import benchmark_analysis_costs
from gamingcreator.application.benchmark_inventory_binding import (
    MAX_INVENTORY_BYTES,
    inventory_result,
)
from gamingcreator.application.benchmark_preparation import (
    bind_manifest,
    freeze_document_v2,
    loads_plan,
)
from gamingcreator.application.providers import CancellationContext
from gamingcreator.application.retrieval import (
    RETRIEVAL_VERSION,
    RetrievalMode,
    load_searchable_timeline,
    search_timeline,
)
from gamingcreator.application.source_inventory import build_source_inventory, discover_sources
from gamingcreator.application.storage import StoredTimeline
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.benchmark_preparation_files import (
    read_bounded,
    read_freeze,
    validate_bound_manifest,
    write_binding,
    write_freeze,
)
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.ffmpeg_signatures import FfmpegSignatureExtractor
from gamingcreator.infrastructure.local_embeddings import LocalEmbeddingProvider
from gamingcreator.infrastructure.retrieval_runtime import (
    json_text,
    require_project,
    run_search_document,
    write_json,
)
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore


def _load_benchmark_manifest(input_path: Path, binding_path: Path | None) -> BenchmarkManifest:
    try:
        if binding_path is not None:
            input_bytes = read_bounded(input_path)
            validate_bound_manifest(binding_path, input_bytes)
            return loads_manifest(input_bytes.decode("utf-8-sig"))
        else:
            return loads_manifest(input_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        raise AppError("input.benchmark", "评测清单不符合冻结标签合同。", ExitCode.INPUT) from None


async def _benchmark_source_records(
    store: SqliteTimelineStore, media: tuple[BenchmarkMedia, ...]
) -> tuple[list[StoredTimeline], list[JsonValue]]:
    cost_timelines = []
    provenance: list[JsonValue] = []
    for source in media:
        try:
            timeline = await load_searchable_timeline(store, source.run_id)
            cost_timelines.append(timeline)
            provenance.append(
                {
                    "runId": source.run_id,
                    "pipelineVersion": timeline.run.configuration.pipeline_version,
                    "configHash": timeline.run.config_hash,
                }
            )
        except AppError as error:
            if error.code in {"retrieval.coverage_gap", "storage.run_incomplete"}:
                raise
            # Other storage/read issues still allow cost rows to be partial.
    return cost_timelines, provenance


async def _verify_benchmark_source(store: SqliteTimelineStore, source: BenchmarkMedia) -> None:
    timeline = await load_searchable_timeline(store, source.run_id)
    asset = timeline.run.asset
    if (asset.media_id, asset.sha256, asset.duration_us) != (
        source.media_id,
        source.sha256,
        source.duration_us,
    ):
        raise ValueError("Benchmark source mismatch.")


async def execute_benchmark(
    project: Path,
    input_path: Path,
    output_path: Path,
    repository: Path,
    *,
    mode: RetrievalMode = "hybrid",
    min_similarity: float = 0.80,
    binding_path: Path | None = None,
) -> dict[str, JsonValue]:
    require_project(project)
    manifest = _load_benchmark_manifest(input_path, binding_path)
    store = await SqliteTimelineStore.open(project)
    try:
        provider = LocalEmbeddingProvider.from_manifest(repository) if mode != "lexical" else None

        async def verify(media: BenchmarkMedia) -> None:
            await _verify_benchmark_source(store, media)

        retrieval_ids: dict[str, str] = {}

        async def search(query: BenchmarkQuery) -> tuple[BenchmarkHit, ...]:
            timeline = await load_searchable_timeline(store, query.run_id)
            began = perf_counter()
            result = await search_timeline(
                timeline,
                query.text,
                mode=mode,
                embedding_provider=provider,
                min_similarity=min_similarity,
            )
            elapsed = round((perf_counter() - began) * 1000)
            retrieval_ids[query.query_id] = await store.persist_search(
                result,
                run_search_document(
                    result,
                    elapsed,
                    {event.event_id: event.uncertainty for event in timeline.events},
                ),
                elapsed_ms=elapsed,
                top_k=10,
                embedding_space=provider.space if provider else None,
            )
            return tuple(
                BenchmarkHit(
                    item.event_id or item.candidate_id,
                    item.source_range.start_us,
                    item.source_range.end_us,
                    rank,
                )
                for rank, item in enumerate(result.candidates, 1)
            )

        cost_timelines, provenance = await _benchmark_source_records(store, manifest.media)
        report = await run_benchmark(
            manifest,
            search,
            verify_media=verify,
            runner_metadata={
                "retrievalMode": mode,
                "retrievalVersion": RETRIEVAL_VERSION,
                "minSimilarity": min_similarity,
                "minSemanticMargin": 0.02,
                "runs": provenance,
                "embeddingRevision": provider.space.revision_scope if provider else None,
            },
            costs=benchmark_analysis_costs(
                cost_timelines, all_runs_loaded=len(cost_timelines) == len(manifest.media)
            ),
        )
        for row in cast(list[dict[str, JsonValue]], report["queries"]):
            row["retrievalId"] = retrieval_ids.get(cast(str, row["queryId"]))
        write_json(output_path, report)
        return report
    finally:
        await store.close()


async def execute_freeze_benchmark(
    input_path: Path,
    output: Path,
    repository: Path,
    inventory_path: Path | None = None,
    auto_inventory: bool = False,
) -> dict[str, object]:
    if auto_inventory and inventory_path is not None:
        raise AppError(
            "input.benchmark_preparation",
            "自动盘点与上传盘点报告不能同时使用。",
            ExitCode.INPUT,
        )
    try:
        data = read_bounded(input_path)
        inventory = (
            None
            if inventory_path is None
            else (inventory_path, read_bounded(inventory_path, MAX_INVENTORY_BYTES))
        )
        plan = loads_plan(data.decode("utf-8-sig"))
        processor = FfmpegMediaProcessor(repository)
        assets = {}
        planned: list[Path] = []
        for source in plan.sources:
            path = Path(source.path)
            if not path.is_absolute():
                path = input_path.parent / path
            planned.append(path.resolve())
            assets[source.source_id] = await processor.probe(
                planned[-1], CancellationContext("benchmark-freeze", timeout_seconds=300)
            )
        with tempfile.TemporaryDirectory(prefix="gc-auto-inventory-") as scratch:
            if auto_inventory:
                # Same builder and serializer as ``inventory-sources``. The report reaches disk
                # only inside the freeze bundle; the scratch copy feeds the writer's recheck.
                report = await build_source_inventory(
                    discover_sources(planned), processor, FfmpegSignatureExtractor(repository)
                )
                report_bytes = json_text(report).replace("\n", os.linesep).encode("utf-8")
                scratch_report = Path(scratch) / "source-inventory.json"
                scratch_report.write_bytes(report_bytes)
                inventory = (scratch_report, report_bytes)
            frozen = freeze_document_v2(
                plan,
                assets,
                datetime.now(UTC).isoformat(),
                None if inventory is None else inventory[1],
            )
            hashes = write_freeze(input_path, data, frozen, output, inventory)
        generated = "auto" if auto_inventory else "provided" if inventory is not None else None
        return {
            "schemaVersion": "benchmark-preparation-result-v1",
            "output": str(output.resolve()),
            "files": hashes,
            "frozenAt": frozen["frozenAt"],
            "preparation": frozen["preparation"],
            "sourceInventory": {
                **inventory_result(cast("dict[str, object] | None", frozen["sourceInventory"])),
                "generated": generated,
            },
            "qualityGate": None,
            "paidRequestsSent": 0,
        }
    except (OSError, ValueError, UnicodeError, TypeError, KeyError, RecursionError):
        raise AppError(
            "input.benchmark_preparation",
            "验收计划／来源／新输出目录无效，未开始分析。",
            ExitCode.INPUT,
        ) from None


async def execute_bind_benchmark(
    directory: Path, project: Path, runs_path: Path, partition: str, output: Path
) -> dict[str, object]:
    require_project(project)
    try:
        frozen, freeze_sha = read_freeze(directory)

        def pairs(items: list[tuple[str, object]]) -> dict[str, object]:
            result = {}
            for key, value in items:
                if key in result:
                    raise ValueError("运行映射含重复字段。")
                result[key] = value
            return result

        runs = json.loads(read_bounded(runs_path).decode("utf-8-sig"), object_pairs_hook=pairs)
        if (
            type(runs) is not dict
            or not runs
            or any(type(value) is not str or not value.strip() for value in runs.values())
            or len(set(runs.values())) != len(runs)
        ):
            raise ValueError("运行映射无效。")
        store = await SqliteTimelineStore.open(project, read_only=True)
        try:
            timelines = {
                key: await load_searchable_timeline(store, value) for key, value in runs.items()
            }
            manifest = bind_manifest(frozen, timelines, partition)
            provenance = {
                "schemaVersion": "benchmark-binding-v1",
                "freezeSha256": freeze_sha,
                "frozenAt": frozen["frozenAt"],
                "partition": partition,
                "runs": [
                    {
                        "sourceId": key,
                        "runId": value.run.run_id,
                        "configHash": value.run.config_hash,
                        "pipelineVersion": value.run.configuration.pipeline_version,
                    }
                    for key, value in timelines.items()
                ],
                "preparation": frozen["preparation"],
                "qualityGate": None,
                "humanCandidateLabels": None,
                "paidRequestsSent": 0,
            }
            hashes = write_binding(
                directory=directory,
                freeze_sha256=freeze_sha,
                output=output,
                project=project,
                manifest=manifest,
                provenance=provenance,
            )
            return {
                "schemaVersion": "benchmark-preparation-result-v1",
                "output": str(output.resolve()),
                "files": hashes,
                "preparation": frozen["preparation"],
                "qualityGate": None,
                "paidRequestsSent": 0,
            }
        finally:
            await store.close()
    except (OSError, ValueError, UnicodeError, TypeError, KeyError, RecursionError):
        raise AppError(
            "input.benchmark_binding",
            "冻结资料／运行映射／来源身份／新输出目录无效，未检索。",
            ExitCode.INPUT,
        ) from None
