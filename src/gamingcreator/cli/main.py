import argparse
import asyncio
import json
import os
import sys
import tempfile
from collections.abc import Callable, Sequence
from datetime import UTC, datetime
from math import isfinite
from pathlib import Path
from time import perf_counter
from typing import Never, cast
from uuid import uuid4

from gamingcreator import __version__
from gamingcreator.application.acceptance_readiness import (
    build_acceptance_readiness,
    write_acceptance_readiness,
)
from gamingcreator.application.analysis import (
    AnalyzeOutcome,
    planned_identity,
    prepare_media,
)
from gamingcreator.application.analysis_reuse import (
    ReuseMatch,
    find_matches,
    reuse_report,
)
from gamingcreator.application.benchmark import (
    BenchmarkHit,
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
from gamingcreator.application.coverage_gap_report import (
    build_coverage_gap_report,
    write_coverage_gap_report,
)
from gamingcreator.application.detail_query import MAX_MANIFEST_BYTES, loads_constraint
from gamingcreator.application.inputs import (
    AnalyzeInput,
    PreparedAnalyze,
    prepare_analyze,
)
from gamingcreator.application.ocr_frames import DEFAULT_LANGUAGES
from gamingcreator.application.providers import CancellationContext
from gamingcreator.application.retrieval import (
    RETRIEVAL_VERSION,
    RetrievalMode,
    load_searchable_timeline,
    search_timeline,
)
from gamingcreator.application.source_inventory import (
    build_source_inventory,
    discover_sources,
    ensure_output_outside_sources,
    inventory_summary,
)
from gamingcreator.application.tasks import all_tasks_payload, tasks_payload
from gamingcreator.cli.creation import execute_plan_creation
from gamingcreator.cli.creation_render import execute_render_creation
from gamingcreator.cli.music import execute_register_music
from gamingcreator.cli.ocr_frames import execute_ocr_frames
from gamingcreator.cli.shot_boundaries import execute_detect_shots
from gamingcreator.cli.static_observation_generation import (
    execute_dispatch_static_observation_generation,
    execute_prepare_static_observation_generation,
    execute_resume_static_observation_generation,
)
from gamingcreator.cli.static_observations import (
    execute_import_static_observations,
    execute_search_static_observations,
)
from gamingcreator.domain.creation_presentation import PresentationOptions
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure import media_preparation_runtime
from gamingcreator.infrastructure.analysis_runtime import (
    execute_analyze,
    require_analysis_config,
    require_project_space,
)
from gamingcreator.infrastructure.analysis_runtime import (
    vision_for_run as vision_for_run,
)
from gamingcreator.infrastructure.asr_words import transcribe_project_words
from gamingcreator.infrastructure.benchmark_preparation_files import (
    read_bounded,
    read_freeze,
    validate_bound_manifest,
    write_binding,
    write_freeze,
)
from gamingcreator.infrastructure.deepseek_vision import MAX_IMAGE_WIDTH_V5
from gamingcreator.infrastructure.detail_query_sidecar import match_refinement
from gamingcreator.infrastructure.ffmpeg_fullres import FfmpegFullResolutionFrames
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.ffmpeg_render import FfmpegCreationRenderer
from gamingcreator.infrastructure.ffmpeg_shots import FfmpegShotDetector
from gamingcreator.infrastructure.ffmpeg_signatures import FfmpegSignatureExtractor
from gamingcreator.infrastructure.local_embeddings import LocalEmbeddingProvider
from gamingcreator.infrastructure.local_files import LocalInputReader
from gamingcreator.infrastructure.media_preparation_runtime import (
    require_media_preparation_config as _media_preparation_config,
)
from gamingcreator.infrastructure.media_preparation_runtime import (
    require_resumable_project as require_resumable_project,
)
from gamingcreator.infrastructure.retrieval_runtime import (
    execute_project_detail_match,
    execute_project_search,
    execute_search,
    execute_search_detail_match,
)
from gamingcreator.infrastructure.retrieval_runtime import (
    json_text as _json_text,
)
from gamingcreator.infrastructure.retrieval_runtime import (
    require_project as _require_project,
)
from gamingcreator.infrastructure.retrieval_runtime import (
    run_search_document as _search_document,
)
from gamingcreator.infrastructure.retrieval_runtime import (
    write_json as _write_json,
)
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine


class CliParser(argparse.ArgumentParser):
    def error(self, message: str) -> Never:
        raise AppError("input.arguments", "参数格式错误，请使用 --help 查看命令。", ExitCode.INPUT)


def _parser() -> CliParser:
    parser = CliParser(prog="gamingcreator", description="本地游戏素材分析与检索开发工具")
    parser.add_argument("--version", action="version", version=f"gamingcreator {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)
    analyze = commands.add_parser("analyze", help="分析本地视频")
    analyze.add_argument("video", type=Path)
    analyze.add_argument("--project", type=Path, required=True)
    analyze.add_argument("--config", type=Path)
    analyze.add_argument("--max-cost-cny")
    analyze.add_argument("--resume")
    analyze.add_argument(
        "--window-failure-policy",
        choices=("stop-v1", "isolate-schema-v1"),
        default="stop-v1",
        help="显式隔离已结账的内容结构拒绝；有缺口仍不算完成",
    )
    analyze.add_argument(
        "--allow-reanalysis",
        action="store_true",
        help="同一录像已有相同设置的任务时，仍另起一次付费分析（默认停止并给出任务ID）",
    )
    analyze.add_argument(
        "--retry-uncertain",
        action="store_true",
        help="显式允许重试费用未确认的未完成窗口，预留费用继续计入原预算",
    )
    reuse = commands.add_parser(
        "check-analysis-reuse", help="只读：这段录像用这份配置是否已有分析任务（不分析、不花钱）"
    )
    reuse.add_argument("video", type=Path)
    reuse.add_argument("--project", type=Path, required=True)
    reuse.add_argument("--config", type=Path, required=True)
    prepare = commands.add_parser("prepare-media", help="离线准备素材，保存后等待显式分析")
    prepare.add_argument("video", type=Path)
    prepare.add_argument("--project", type=Path, required=True)
    prepare.add_argument("--config", type=Path)
    prepare.add_argument("--max-cost-cny", help="保存后续分析的费用上限；准备不会调用模型")
    prepare.add_argument("--resume", help="按原配置续准备，只接受尚未开始模型分析的任务")
    prepare.add_argument("--timeout-seconds", type=float, default=3600)
    batch = commands.add_parser(
        "prepare-media-batch", help="一次清单逐素材离线准备，支持原批次续跑"
    )
    batch.add_argument("--project", type=Path, required=True)
    batch.add_argument("--input", type=Path, help="media-batch-input-v1素材清单")
    batch.add_argument("--config", type=Path)
    batch.add_argument("--max-cost-cny", help="保存每个任务后续上限，准备不预留费用")
    batch.add_argument("--resume", help="按原批次ID续准备，不能覆盖清单／配置／限额")
    batch.add_argument("--timeout-seconds", type=float, help="每素材期限；续跑默认保留原值")
    tasks = commands.add_parser("tasks", help="查看已保存素材任务、阶段、原配置和费用")
    tasks.add_argument("--project", type=Path, required=True)
    tasks.add_argument("--run", help="只查看一个任务")
    tasks.add_argument("--limit", type=int, default=100)
    tasks.add_argument("--offset", type=int, default=0)
    readiness = commands.add_parser(
        "acceptance-readiness",
        help="只读汇总项目验收资格与阻断，不宣称通过",
    )
    readiness.add_argument("--project", type=Path, required=True)
    readiness.add_argument("--limit", type=int, help="可选：只读一页任务（默认读全部任务）")
    readiness.add_argument("--offset", type=int, default=0)
    readiness.add_argument(
        "--output",
        type=Path,
        help="可选：把 readiness JSON 写到本地路径",
    )
    gaps = commands.add_parser(
        "coverage-gap-report",
        help="只读汇总覆盖缺口 run／拒窗，不清除缺口、不代选 A／B／D",
    )
    gaps.add_argument("--project", type=Path, required=True)
    gaps.add_argument("--limit", type=int, default=100)
    gaps.add_argument("--offset", type=int, default=0)
    gaps.add_argument(
        "--coverage",
        type=Path,
        help="可选：显式 analysis_coverage.json（无任务行时也可只读汇总）",
    )
    gaps.add_argument(
        "--output",
        type=Path,
        help="可选：把 coverage-gap-report JSON 写到本地路径",
    )
    inventory = commands.add_parser(
        "inventory-sources",
        help="盘点本地素材并检测共用画面证据，不分析、不分组",
    )
    inventory.add_argument("--input", type=Path, nargs="+", required=True)
    inventory.add_argument("--output", type=Path, required=True)
    music = commands.add_parser(
        "register-music", help="登记本地音乐及权利声明，不下载或验证商业许可"
    )
    music.add_argument("--input", type=Path, required=True)
    music.add_argument("--title", required=True)
    music.add_argument("--source-description", required=True)
    music.add_argument(
        "--license-status", choices=("unknown", "user_declared", "test_only"), required=True
    )
    music.add_argument("--license-evidence", type=Path)
    render = commands.add_parser("render-creation", help="核对已有创作方案并用本机FFmpeg生成MP4")
    render.add_argument("--project", type=Path, required=True)
    render.add_argument("--creation", type=Path, required=True)
    render.add_argument("--output", type=Path, required=True)
    render.add_argument("--width", type=int, default=1280)
    render.add_argument("--height", type=int, default=720)
    render.add_argument("--subtitles", choices=("none", "sidecar", "burn"), default="none")
    render.add_argument("--safe-area-margin", type=int, default=0)
    render.add_argument("--badge-text", default=None)
    render.add_argument(
        "--badge-corner",
        choices=("top-left", "top-right", "bottom-left", "bottom-right"),
        default="bottom-left",
    )
    creation = commands.add_parser("plan-creation", help="已有Completed素材的离线模板创作方案")
    creation.add_argument("--project", type=Path, required=True)
    creation.add_argument("--run", nargs="+", required=True)
    creation.add_argument("--brief", type=Path, required=True)
    creation.add_argument("--output", type=Path, required=True)
    creation.add_argument("--event", nargs="*", default=[])
    creation.add_argument("--fps", type=int, default=30)
    creation.add_argument(
        "--select",
        choices=[
            "showcase",
            "guide-steps",
            "campaign-topics",
            "commentary-segments",
            "live-cut",
            "highlight-climax",
            "highlight-evidence",
            "ad-hook",
            "ad-evidence-hook",
            "ad-evidence-demo",
            "chronological",
            "hook-first",
            "reverse",
        ],
    )
    proxy = commands.add_parser(
        "make-proxy",
        help="为一条或多条已准备／已分析任务生成或复用低分辨率编辑代理（仅预览用，成片仍用原片）；有严格大小上限",
    )
    proxy.add_argument("--project", type=Path, required=True)
    proxy.add_argument(
        "--run",
        action="append",
        dest="runs",
        default=None,
        help="任务 run id，可重复以排队多条；与 --all-eligible 互斥",
    )
    proxy.add_argument(
        "--all-eligible",
        action="store_true",
        help="对本项目全部合格的已准备／已分析任务排队生成代理",
    )
    shots = commands.add_parser(
        "detect-shots",
        help="本地检测一个任务原片的镜头切换与黑屏，并标出跨镜头事件；只读、不花钱",
    )
    shots.add_argument("--project", type=Path, required=True)
    shots.add_argument("--run", required=True)
    shots.add_argument("--output", type=Path, required=True, help="新报告JSON路径")
    knowledge_import = commands.add_parser(
        "import-knowledge",
        help="从本机文件夹批量导入 txt／md（可选截图／PDF）到游戏知识库；不联网",
    )
    knowledge_import.add_argument("--game", required=True)
    knowledge_import.add_argument("--directory", type=Path, required=True)
    knowledge_import.add_argument(
        "--source-kind",
        required=True,
        choices=["official", "wiki", "user"],
    )
    knowledge_import.add_argument("--source-label", default="", help="来源说明，写入每条 citation")
    knowledge_import.add_argument(
        "--include-media",
        action="store_true",
        help="同时导入目录内截图／PDF（本机 OCR）",
    )
    ocr = commands.add_parser(
        "ocr-frames",
        help="用Windows自带文字识别读取一个任务取帧时刻的原片画面文字；只读、不下载、不花钱",
    )
    ocr.add_argument("--project", type=Path, required=True)
    ocr.add_argument("--run", required=True)
    ocr.add_argument("--output", type=Path, required=True, help="新报告JSON路径")
    ocr.add_argument("--every", type=int, default=1, help="每N个取帧识别一个（默认全部）")
    ocr.add_argument(
        "--languages",
        nargs="+",
        default=list(DEFAULT_LANGUAGES),
        help="识别语言标签，只用本机已有的（默认 zh-Hans-CN en-US）",
    )
    words = commands.add_parser(
        "transcribe-words",
        help="对已有任务做本机逐词识别，写出独立结果，不改旧转录",
    )
    words.add_argument("--project", type=Path, required=True)
    words.add_argument("--run", required=True)
    words.add_argument("--model", required=True, help="本机已安装的识别模型名称")
    freeze = commands.add_parser("freeze-benchmark", help="本地登记原素材并冻结验收查询，不分析")
    freeze.add_argument("--input", type=Path, required=True)
    freeze.add_argument("--output", type=Path, required=True)
    freeze.add_argument("--inventory", type=Path, help="素材盘点报告JSON（可选，最大4MiB）")
    freeze.add_argument(
        "--auto-inventory",
        action="store_true",
        help="冻结时对计划中的全部录像本机盘点（不花钱，与--inventory互斥）",
    )
    bind = commands.add_parser("bind-benchmark", help="把冻结验收素材绑定到已完成运行，不检索")
    bind.add_argument("--freeze", type=Path, required=True)
    bind.add_argument("--project", type=Path, required=True)
    bind.add_argument("--runs", type=Path, required=True)
    bind.add_argument("--partition", choices=("development", "test"), default="test")
    bind.add_argument("--output", type=Path, required=True)
    search = commands.add_parser("search", help="用自然语言检索已完成的时间线")
    search.add_argument("query")
    search.add_argument("--project", type=Path, required=True)
    search.add_argument("--run", required=True)
    search.add_argument("--top-k", type=int, default=10)
    search.add_argument("--format", choices=("json",), default="json")
    search.add_argument("--mode", choices=("lexical", "semantic", "hybrid"), default="hybrid")
    search.add_argument("--min-similarity", type=float, default=0.80)
    project_search = commands.add_parser("search-project", help="一次需求联合检索多个已完成录像")
    project_search.add_argument("query")
    project_search.add_argument("--project", type=Path, required=True)
    project_search.add_argument(
        "--run", action="append", required=True, help="明确选择任务，可重复参数"
    )
    project_search.add_argument("--top-k", type=int, default=10)
    project_search.add_argument(
        "--mode", choices=("lexical", "semantic", "hybrid"), default="hybrid"
    )
    project_search.add_argument("--min-similarity", type=float, default=0.80)
    project_search.add_argument("--detail-profile", choices=("v1", "v2", "v3", "v4", "v5"))
    benchmark = commands.add_parser("benchmark", help="执行冻结人工标签评测")
    benchmark.add_argument("--input", type=Path, required=True)
    benchmark.add_argument("--project", type=Path, required=True)
    benchmark.add_argument("--output", type=Path, required=True)
    benchmark.add_argument("--mode", choices=("lexical", "semantic", "hybrid"), default="hybrid")
    benchmark.add_argument("--min-similarity", type=float, default=0.80)
    benchmark.add_argument(
        "--binding", type=Path, help="复核冻结绑定，只允许追加候选人评与复核状态"
    )
    detail = commands.add_parser("match-details", help="离线匹配同主体属性条件清单")
    detail.add_argument("--project", type=Path, required=True)
    detail.add_argument("--run", required=True)
    detail.add_argument("--event", required=True)
    detail.add_argument("--input", type=Path, required=True)
    detail.add_argument("--profile", choices=("v1", "v2", "v3", "v4", "v5"), default="v2")
    detail.add_argument(
        "--save-match", action="store_true", help="在已发布精分析旁保存独立匹配记录"
    )
    project_detail = commands.add_parser(
        "match-project-details", help="按明确复合条件核对多段录像的已保存精结果"
    )
    project_detail.add_argument("--project", type=Path, required=True)
    project_detail.add_argument("--run", action="append", required=True)
    project_detail.add_argument("--input", type=Path, required=True)
    project_detail.add_argument("--profile", choices=("v1", "v2", "v3", "v4", "v5"), default="v2")
    project_detail.add_argument(
        "--status", choices=("all", "full", "partial", "no_match", "unverified"), default="all"
    )
    project_detail.add_argument("--limit", type=int, default=20)
    project_detail.add_argument("--offset", type=int, default=0)
    project_detail.add_argument("--snapshot", help="沿用上页结果身份；变化时拒绝")
    search_detail = commands.add_parser(
        "match-search-details", help="为已保存原排名补明确条件依据，不再搜索"
    )
    search_detail.add_argument("--project", type=Path, required=True)
    search_detail.add_argument("--search", required=True)
    search_detail.add_argument("--search-sha256", required=True)
    search_detail.add_argument("--input", type=Path, required=True)
    search_detail.add_argument("--profile", choices=("v1", "v2", "v3", "v4", "v5"), default="v2")
    import_static = commands.add_parser(
        "import-static-observations",
        help="导入一个已完成录像上的不可变静态声明集合",
    )
    import_static.add_argument("--project", type=Path, required=True)
    import_static.add_argument("--run", required=True)
    import_static.add_argument("--collection", required=True)
    import_static.add_argument("--input", type=Path, required=True)
    import_static.add_argument("--format", choices=("json",), default="json")
    search_static = commands.add_parser(
        "search-static-observations",
        help="按同主体／同部件 typed 条件检索一个静态声明集合",
    )
    search_static.add_argument("--project", type=Path, required=True)
    search_static.add_argument("--run", required=True)
    search_static.add_argument("--collection", required=True)
    search_static.add_argument("--input", type=Path, required=True)
    search_static.add_argument("--format", choices=("json",), default="json")
    prepare_static = commands.add_parser(
        "prepare-static-observation-generation",
        help="离线冻结一个已完成注册帧的静态生成提案，不调用模型",
    )
    prepare_static.add_argument("--project", type=Path, required=True)
    prepare_static.add_argument("--run", required=True)
    prepare_static.add_argument("--collection", required=True)
    prepare_static.add_argument("--evidence", required=True)
    prepare_static.add_argument("--output", type=Path, required=True)
    dispatch_static = commands.add_parser(
        "dispatch-static-observation-generation",
        help="按冻结提案与人类授权至多显式发送一次单帧静态观察请求",
    )
    dispatch_static.add_argument("--project", type=Path, required=True)
    dispatch_static.add_argument("--proposal", type=Path, required=True)
    dispatch_static.add_argument("--authorization", type=Path, required=True)
    resume_static = commands.add_parser(
        "resume-static-observation-generation",
        help="只恢复既有尝试的本地结算与发布，不重新发送图片",
    )
    resume_static.add_argument("--project", type=Path, required=True)
    resume_static.add_argument("--proposal", type=Path, required=True)
    resume_static.add_argument("--authorization", type=Path, required=True)
    return parser


async def execute_detail_match(
    project: Path,
    run_id: str,
    event_id: str,
    input_path: Path,
    *,
    profile: str = "v2",
    save: bool = False,
) -> dict[str, object]:
    _require_project(project)
    try:
        with input_path.open("rb") as source:
            content = source.read(MAX_MANIFEST_BYTES + 1)
        if len(content) > MAX_MANIFEST_BYTES:
            raise ValueError("Oversized query.")
        constraint = loads_constraint(content.decode("utf-8"))
    except (OSError, UnicodeError, ValueError):
        raise AppError(
            "input.detail_query", "属性条件清单无效或超过1MiB。", ExitCode.INPUT
        ) from None
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        timeline = await load_searchable_timeline(store, run_id)
        return match_refinement(project, timeline, event_id, constraint, profile=profile, save=save)
    finally:
        await store.close()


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
    _require_project(project)
    try:
        if binding_path is not None:
            input_bytes = read_bounded(input_path)
            validate_bound_manifest(binding_path, input_bytes)
            manifest = loads_manifest(input_bytes.decode("utf-8-sig"))
        else:
            manifest = loads_manifest(input_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError):
        raise AppError("input.benchmark", "评测清单不符合冻结标签合同。", ExitCode.INPUT) from None
    store = await SqliteTimelineStore.open(project)
    try:
        provider = LocalEmbeddingProvider.from_manifest(repository) if mode != "lexical" else None

        async def verify(media: BenchmarkMedia) -> None:
            source = media
            timeline = await load_searchable_timeline(store, source.run_id)
            asset = timeline.run.asset
            if (asset.media_id, asset.sha256, asset.duration_us) != (
                source.media_id,
                source.sha256,
                source.duration_us,
            ):
                raise ValueError("Benchmark source mismatch.")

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
                _search_document(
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

        cost_timelines = []
        provenance: list[JsonValue] = []
        for source in manifest.media:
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
        _write_json(output_path, report)
        return report
    finally:
        await store.close()


async def _execute_transcribe_words(
    project: Path, run_id: str, model: str, repository: Path
) -> dict[str, object]:
    summary = await transcribe_project_words(project, run_id, model, repository)
    return summary.to_json()


async def execute_check_analysis_reuse(
    video: Path, project: Path, config_path: Path, repository: Path
) -> dict[str, object]:
    """Would ``analyze`` stop for this recording and configuration? Read-only, no model."""
    reader = LocalInputReader()
    config = reader.load_config(config_path)
    # The same acceptance rules as analyze, so the answer matches what analyze would do.
    require_analysis_config(config)
    video = reader.validate_video(video)
    asset = await FfmpegMediaProcessor(repository).probe(video, CancellationContext("probe", 120))
    matches: tuple[ReuseMatch, ...] = ()
    if (project / "timeline.sqlite3").is_file():
        try:
            store = await SqliteTimelineStore.open(project, read_only=True)
        except AppError as error:
            if error.code != "storage.migration_required":
                raise
            # A read-only check cannot upgrade the project; analyze migrates it first.
            return {
                **reuse_report(asset.source_path.name, asset.sha256, video, ()),
                "wouldStop": None,
                "code": error.code,
                "message": "项目数据库需要先升级，只读核对无法回答；运行分析时会先升级再检查。",
                "project": str(project),
            }
        try:
            matches = await find_matches(store, asset.sha256, planned_identity(config))
        finally:
            await store.close()
    report = reuse_report(asset.source_path.name, asset.sha256, video, matches)
    return {**report, "project": str(project)}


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
                report_bytes = _json_text(report).replace("\n", os.linesep).encode("utf-8")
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
    _require_project(project)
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


async def execute_acceptance_readiness(
    project: Path,
    *,
    limit: int | None = None,
    offset: int = 0,
    output: Path | None = None,
) -> dict[str, object]:
    """Read-only acceptance readiness from saved tasks; never claims pass."""
    _require_project(project)
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        if limit is None and offset == 0:
            tasks_document = await all_tasks_payload(store)
        else:
            tasks_document = await tasks_payload(
                store, limit=100 if limit is None else limit, offset=offset
            )
        document = build_acceptance_readiness(tasks_document, project=str(project.resolve()))
        if output is not None:
            written = write_acceptance_readiness(document, output)
            document = dict(document)
            document["outputPath"] = str(written)
        return document
    finally:
        await store.close()


async def execute_coverage_gap_report(
    project: Path,
    *,
    limit: int = 100,
    offset: int = 0,
    coverage: Path | None = None,
    output: Path | None = None,
) -> dict[str, object]:
    """Read-only coverage-gap runs/windows; never clears gaps or picks A/B/D."""
    _require_project(project)
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        tasks_document = await tasks_payload(store, limit=limit, offset=offset)
        document = build_coverage_gap_report(
            tasks_document,
            project=project.resolve(),
            coverage=coverage.resolve() if coverage is not None else None,
        )
        if output is not None:
            written = write_coverage_gap_report(document, output)
            document = dict(document)
            document["outputPath"] = str(written)
        return document
    finally:
        await store.close()


async def execute_inventory_sources(inputs: list[Path], output: Path, repository: Path) -> None:
    """Local source inventory: hashes, probes and shared-footage evidence; no grouping."""
    sources = discover_sources(inputs)
    ensure_output_outside_sources(output, inputs, sources)
    report = await build_source_inventory(
        sources, FfmpegMediaProcessor(repository), FfmpegSignatureExtractor(repository)
    )
    _write_json(output, report)
    for line in inventory_summary(report):
        print(line)
    print(f"报告已保存：{output}")


async def execute_tasks(
    project: Path, *, limit: int = 100, offset: int = 0, run_id: str | None = None
) -> dict[str, object]:
    _require_project(project)
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        document = await tasks_payload(
            store, limit=limit, offset=offset, run_id=run_id, include_next_command=True
        )
        document["project"] = str(project.resolve())
        return document
    finally:
        await store.close()


def _print_media_batch_progress(document: dict[str, object]) -> None:
    rows = cast(list[dict[str, object]], document["items"])
    print(
        json.dumps(
            {
                "schemaVersion": "media-batch-progress-v1",
                "batchId": document["batchId"],
                "status": document["status"],
                "finishedItems": sum(row["verifiedThisInvocation"] is True for row in rows),
                "totalItems": len(rows),
            },
            ensure_ascii=False,
        ),
        file=sys.stderr,
    )


async def execute_prepare_media_batch(
    project: Path,
    repository: Path,
    *,
    input_path: Path | None = None,
    config_path: Path | None = None,
    max_cost_cny: str | None = None,
    resume: str | None = None,
    timeout_seconds: float | None = None,
    on_progress: Callable[[dict[str, object]], None] | None = None,
) -> dict[str, object]:
    return await media_preparation_runtime.execute_prepare_media_batch(
        project,
        repository,
        input_path=input_path,
        config_path=config_path,
        max_cost_cny=max_cost_cny,
        resume=resume,
        timeout_seconds=timeout_seconds,
        on_progress=_print_media_batch_progress if on_progress is None else on_progress,
    )


async def execute_prepare_media(
    prepared: PreparedAnalyze, repository: Path, *, timeout_seconds: float = 3600
) -> dict[str, object]:
    if not isfinite(timeout_seconds) or timeout_seconds <= 0:
        raise AppError("input.prepare", "素材准备期限必须是有限正数。", ExitCode.INPUT)
    project = prepared.project.resolve()
    require_project_space(project)
    media = FfmpegMediaProcessor(repository)
    started = perf_counter()
    asset = None
    if prepared.resume is None:
        config = prepared.config
    else:
        _require_project(project)
        preview = await SqliteTimelineStore.open(project, read_only=True)
        try:
            config = (await preview.load_run(prepared.resume)).configuration.analysis
        finally:
            await preview.close()
    config = _media_preparation_config(config)
    if prepared.resume is None:
        asset = await media.probe(
            prepared.video, CancellationContext("probe", min(120, timeout_seconds))
        )
    remaining = timeout_seconds - (perf_counter() - started)
    if remaining <= 0:
        raise AppError("media.timeout", "素材准备达到时间上限。", ExitCode.INPUT)
    store = await SqliteTimelineStore.open(project)
    try:
        result = await prepare_media(
            prepared,
            media,
            store,
            project,
            run_id=prepared.resume or uuid4().hex,
            asset=asset,
            max_image_width=MAX_IMAGE_WIDTH_V5,
            timeout_seconds=remaining,
        )
        stored = await store.load_run(result.run_id)
        return {
            "schemaVersion": 1,
            "runId": result.run_id,
            "mediaId": result.media_id,
            "status": "media_prepared",
            "runStatus": str(stored.status),
            "sourceSha256": stored.asset.sha256,
            "durationUs": stored.asset.duration_us,
            "samplingIntervalMs": config.sampling_interval_ms,
            "imageCount": result.image_count,
            "audioAvailable": result.audio_available,
            "plannedWindows": result.window_count,
            "plannedUploadFrames": result.upload_frame_count,
            "coverageFits": result.coverage_fits,
            "maxRequests": config.max_requests,
            "maxInputFrames": config.max_input_frames,
            "savedMaxCostCny": str(stored.configuration.max_cost_cny),
            "modelInvocations": 0,
            "message": "素材已准备，等待显式分析。"
            if result.coverage_fits
            else "素材已准备，但原配置无法覆盖全部窗口；尚未调用模型。请调整配置后准备新任务。",
            "nextCommand": [
                "gamingcreator",
                "analyze",
                str(prepared.video),
                "--project",
                str(project),
                "--resume",
                result.run_id,
            ]
            if result.coverage_fits
            else None,
        }
    finally:
        await store.close()


def _dispatch(args: argparse.Namespace) -> AnalyzeOutcome | dict[str, object] | None:
    if args.command == "import-static-observations":
        return asyncio.run(
            execute_import_static_observations(
                args.project.resolve(),
                args.run,
                args.collection,
                args.input.resolve(),
            )
        )
    if args.command == "search-static-observations":
        return asyncio.run(
            execute_search_static_observations(
                args.project.resolve(),
                args.run,
                args.collection,
                args.input.resolve(),
            )
        )
    if args.command == "prepare-static-observation-generation":
        return asyncio.run(
            execute_prepare_static_observation_generation(
                args.project.resolve(),
                args.run,
                args.collection,
                args.evidence,
                args.output.resolve(),
            )
        )
    if args.command == "dispatch-static-observation-generation":
        return asyncio.run(
            execute_dispatch_static_observation_generation(
                args.project.resolve(),
                args.proposal.resolve(),
                args.authorization.resolve(),
            )
        )
    if args.command == "resume-static-observation-generation":
        return asyncio.run(
            execute_resume_static_observation_generation(
                args.project.resolve(),
                args.proposal.resolve(),
                args.authorization.resolve(),
            )
        )
    if args.command == "search-project":
        return asyncio.run(
            execute_project_search(
                args.project,
                args.run,
                args.query,
                Path.cwd(),
                top_k=args.top_k,
                mode=args.mode,
                min_similarity=args.min_similarity,
                detail_profile=args.detail_profile,
            )
        )
    if args.command == "prepare-media-batch":
        return asyncio.run(
            execute_prepare_media_batch(
                args.project,
                Path.cwd(),
                input_path=args.input,
                config_path=args.config,
                max_cost_cny=args.max_cost_cny,
                resume=args.resume,
                timeout_seconds=args.timeout_seconds,
            )
        )
    if args.command == "freeze-benchmark":
        return asyncio.run(
            execute_freeze_benchmark(
                args.input.resolve(),
                args.output.resolve(),
                Path.cwd(),
                args.inventory.resolve() if args.inventory is not None else None,
                args.auto_inventory,
            )
        )
    if args.command == "bind-benchmark":
        return asyncio.run(
            execute_bind_benchmark(
                args.freeze.resolve(),
                args.project.resolve(),
                args.runs.resolve(),
                args.partition,
                args.output.resolve(),
            )
        )
    if args.command == "inventory-sources":
        asyncio.run(execute_inventory_sources(args.input, args.output.resolve(), Path.cwd()))
        return None
    if args.command == "import-knowledge":
        from gamingcreator.cli.knowledge_import import execute_import_knowledge

        asyncio.run(
            execute_import_knowledge(
                Path.cwd(),
                game=args.game,
                directory=args.directory,
                source_kind=args.source_kind,
                source_label=args.source_label,
                include_media=bool(args.include_media),
            )
        )
        return None
    if args.command == "transcribe-words":
        return asyncio.run(
            _execute_transcribe_words(args.project.resolve(), args.run, args.model, Path.cwd())
        )
    if args.command == "ocr-frames":
        asyncio.run(
            execute_ocr_frames(
                args.project.resolve(),
                args.run,
                args.output.resolve(),
                FfmpegFullResolutionFrames(Path.cwd()),
                WindowsOcrEngine(Path.cwd() / ".cache" / "ocr-frames"),
                Path.cwd() / ".cache" / "ocr-frames",
                every=args.every,
                languages=tuple(args.languages),
            )
        )
        return None
    if args.command == "register-music":
        return asyncio.run(
            execute_register_music(
                Path.cwd(),
                args.input,
                args.title,
                args.source_description,
                args.license_status,
                args.license_evidence,
            )
        )
    if args.command == "render-creation":
        return asyncio.run(
            execute_render_creation(
                args.project,
                args.creation,
                args.output,
                FfmpegCreationRenderer(Path.cwd()),
                args.width,
                args.height,
                args.subtitles,
                presentation=PresentationOptions(
                    args.safe_area_margin,
                    args.badge_text,
                    args.badge_corner,
                ),
            )
        )
    if args.command == "plan-creation":
        return asyncio.run(
            execute_plan_creation(
                args.project,
                args.run,
                args.brief,
                args.output,
                args.event,
                args.fps,
                args.select,
                repository=Path.cwd(),
            )
        )
    if args.command == "make-proxy":
        from gamingcreator.cli.proxy import execute_make_proxy, execute_make_proxy_batch

        project = args.project.resolve()
        runs = list(args.runs) if args.runs else None
        if args.all_eligible or (runs is not None and len(runs) != 1):
            asyncio.run(
                execute_make_proxy_batch(
                    project, Path.cwd(), runs, all_eligible=bool(args.all_eligible)
                )
            )
        else:
            if runs is None or len(runs) != 1:
                from gamingcreator.domain.errors import AppError, ExitCode

                raise AppError(
                    "input.proxy_batch",
                    "请提供至少一个 --run，或使用 --all-eligible。",
                    ExitCode.INPUT,
                )
            asyncio.run(execute_make_proxy(project, runs[0], Path.cwd()))
        return None
    if args.command == "detect-shots":
        asyncio.run(
            execute_detect_shots(
                args.project.resolve(),
                args.run,
                args.output.resolve(),
                FfmpegShotDetector(Path.cwd()),
            )
        )
        return None
    if args.command == "tasks":
        return asyncio.run(
            execute_tasks(
                args.project.resolve(), limit=args.limit, offset=args.offset, run_id=args.run
            )
        )
    if args.command == "acceptance-readiness":
        return asyncio.run(
            execute_acceptance_readiness(
                args.project.resolve(),
                limit=args.limit,
                offset=args.offset,
                output=args.output.resolve() if args.output is not None else None,
            )
        )
    if args.command == "coverage-gap-report":
        return asyncio.run(
            execute_coverage_gap_report(
                args.project.resolve(),
                limit=args.limit,
                offset=args.offset,
                coverage=args.coverage.resolve() if args.coverage is not None else None,
                output=args.output.resolve() if args.output is not None else None,
            )
        )
    if args.command == "match-search-details":
        return asyncio.run(
            execute_search_detail_match(
                args.project.resolve(),
                args.search,
                args.search_sha256,
                read_bounded(args.input).decode("utf-8-sig"),
                profile=args.profile,
            )
        )
    if args.command == "match-project-details":
        return asyncio.run(
            execute_project_detail_match(
                args.project.resolve(),
                args.run,
                read_bounded(args.input).decode("utf-8-sig"),
                profile=args.profile,
                limit=args.limit,
                offset=args.offset,
                status=args.status,
                snapshot=args.snapshot,
            )
        )
    if args.command == "match-details":
        return asyncio.run(
            execute_detail_match(
                args.project.resolve(),
                args.run,
                args.event,
                args.input,
                profile=args.profile,
                save=args.save_match,
            )
        )
    if args.command == "check-analysis-reuse":
        return asyncio.run(
            execute_check_analysis_reuse(
                args.video, args.project.resolve(), args.config, Path.cwd()
            )
        )
    if args.command in ("analyze", "prepare-media"):
        prepared = prepare_analyze(
            AnalyzeInput(
                args.video,
                args.project,
                args.config,
                args.max_cost_cny,
                args.resume,
                args.retry_uncertain if args.command == "analyze" else False,
                args.window_failure_policy if args.command == "analyze" else "stop-v1",
            ),
            LocalInputReader(),
        )
        if args.command == "prepare-media":
            return asyncio.run(
                execute_prepare_media(prepared, Path.cwd(), timeout_seconds=args.timeout_seconds)
            )
        return asyncio.run(
            execute_analyze(
                prepared,
                Path.cwd(),
                allow_reanalysis=args.command == "analyze" and args.allow_reanalysis,
            )
        )
    if args.command == "search" and (
        not args.query.strip() or not args.run.strip() or args.top_k <= 0
    ):
        raise AppError("input.search", "查询、运行 ID 与正数 top-k 均为必需。", ExitCode.INPUT)
    if args.command == "search":
        return asyncio.run(
            execute_search(
                args.project.resolve(),
                args.run,
                args.query,
                Path.cwd(),
                top_k=args.top_k,
                mode=args.mode,
                min_similarity=args.min_similarity,
            )
        )
    return cast(
        dict[str, object],
        asyncio.run(
            execute_benchmark(
                args.project.resolve(),
                args.input,
                args.output,
                Path.cwd(),
                mode=args.mode,
                min_similarity=args.min_similarity,
                binding_path=args.binding.resolve() if args.binding is not None else None,
            )
        ),
    )


def main(argv: Sequence[str] | None = None) -> int:
    try:
        args = _parser().parse_args(argv)
        outcome = _dispatch(args)
    except SystemExit as error:
        return int(error.code) if isinstance(error.code, int) else int(ExitCode.INPUT)
    except KeyboardInterrupt:
        failure = AppError("operation.cancelled", "操作已取消。", ExitCode.CANCELLED)
    except AppError as error:
        failure = error
    except Exception:
        failure = AppError(
            "environment.unexpected", "无法完成操作，请检查本地运行环境。", ExitCode.ENVIRONMENT
        )
    else:
        if isinstance(outcome, dict):
            print(json.dumps(outcome, ensure_ascii=False, default=str))
            if args.command == "benchmark" and outcome.get("qualityGate") is not True:
                return int(ExitCode.BENCHMARK)
            if args.command == "prepare-media-batch":
                return int(cast(int, outcome["exitCode"]))
            if args.command in (
                "dispatch-static-observation-generation",
                "resume-static-observation-generation",
            ):
                return int(cast(int, outcome["exitCode"]))
        elif outcome is not None:
            print(
                json.dumps(
                    {
                        "runId": outcome.run_id,
                        "status": "completed",
                        "mediaId": outcome.media_id,
                        "eventCount": outcome.event_count,
                        "transcriptCount": outcome.transcript_count,
                    },
                    ensure_ascii=False,
                )
            )
        return 0
    print(
        json.dumps(
            {
                "code": failure.code,
                "runId": failure.run_id,
                "retryable": False,
                "message": failure.message,
            },
            ensure_ascii=False,
        ),
        file=sys.stderr,
    )
    return int(failure.exit_code)
