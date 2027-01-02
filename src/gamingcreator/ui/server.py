"""Loopback workspace backed by registered timelines, media and local search."""

import asyncio
import html
import json
import mimetypes
import os
import re
import shutil
import socket
import sys
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from typing import ClassVar
from urllib.parse import parse_qs, quote, urlparse

from gamingcreator.application.detail_query_draft import draft_detail_query
from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004
from gamingcreator.application.retrieval import RetrievalMode
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.asr_models import pinned_asr_catalog
from gamingcreator.infrastructure.asr_words import load_asr_words_projection
from gamingcreator.infrastructure.audio_peaks import audio_peaks
from gamingcreator.infrastructure.ffmpeg_fullres import FfmpegFullResolutionFrames
from gamingcreator.infrastructure.ffmpeg_shots import FfmpegShotDetector
from gamingcreator.infrastructure.knowledge_store import KnowledgeStore
from gamingcreator.infrastructure.music_library import MusicLibrary
from gamingcreator.infrastructure.narration_draft_import import UPLOAD_LIMIT, read_narration_draft
from gamingcreator.infrastructure.ocr_reports import build_run_ocr_report
from gamingcreator.infrastructure.overlay_assets import OverlayAssetLibrary
from gamingcreator.infrastructure.proxy_inventory import (
    proxy_space_csv,
    proxy_space_document,
    reclaim_proxy,
)
from gamingcreator.infrastructure.proxy_lease import proxy_lease
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine
from gamingcreator.ui import package_jobs, script_text
from gamingcreator.ui.analysis_jobs import AnalysisJobs
from gamingcreator.ui.asr_words_jobs import AsrWordsJobs
from gamingcreator.ui.benchmark_workflow import BenchmarkWorkflows
from gamingcreator.ui.brand_templates import TEMPLATE_ROUTES, get_template, save_template
from gamingcreator.ui.creation_budget_scope import resolve_budget_key
from gamingcreator.ui.creation_jobs import CreationJobs, RevisionConflict
from gamingcreator.ui.creation_reasoning_http import reasoning_config, reasoning_post
from gamingcreator.ui.creation_reasoning_service import CreationReasoningService
from gamingcreator.ui.creation_works_http import work_name_post, works_get, works_post
from gamingcreator.ui.frame_text import (
    DENSITIES,
    cached_frame_text_payload,
    scan_frame_text_payload,
)
from gamingcreator.ui.knowledge_web import KnowledgeWeb
from gamingcreator.ui.media import MediaResource, VerifiedMediaCache, byte_range
from gamingcreator.ui.media_preparation import MediaPreparationJobs, preparation_project
from gamingcreator.ui.overlay_jobs import register_asset
from gamingcreator.ui.runtime_identity import runtime_identity
from gamingcreator.ui.service import (
    attach_material_visibility,
    attach_run_previews,
    change_studio_import,
    change_studio_material,
    detail_costs,
    inspect_run,
    match_details,
    project_acceptance_readiness_payload,
    project_coverage_gap_report_payload,
    project_detail_payload,
    project_runs_payload,
    project_search_payload,
    project_tasks_payload,
    registered_media,
    search_detail_payload,
)
from gamingcreator.ui.shots import cached_shots_payload, detect_shots_payload
from gamingcreator.ui.studio_inventory import project_inventory
from gamingcreator.ui.studio_local_picker import (
    create_studio_project,
    studio_native_videos,
    studio_project_locations,
    studio_video_locations,
)
from gamingcreator.ui.studio_observation_generation import studio_observation_generation
from gamingcreator.ui.studio_static_observations import (
    import_studio_observations,
    search_studio_observations,
    studio_static_observations,
)

STATIC = Path(__file__).with_name("static")
# Largest rejected request body still read before replying, so the reply is not lost.
DISCARD_LIMIT = 1_048_576
ASSETS = {
    "/creation": ("creation.html", "text/html; charset=utf-8"),
    "/assets/creation.js": ("creation.js", "text/javascript; charset=utf-8"),
    "/assets/source-clock.js": ("source-clock.js", "text/javascript; charset=utf-8"),
    "/assets/preview-preference.js": ("preview-preference.js", "text/javascript; charset=utf-8"),
    "/assets/screen-text-highlight.js": (
        "screen-text-highlight.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/creation.css": ("creation.css", "text/css; charset=utf-8"),
    "/": ("index.html", "text/html; charset=utf-8"),
    "/assets/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/assets/style.css": ("style.css", "text/css; charset=utf-8"),
    "/acceptance": ("benchmark-workflow.html", "text/html; charset=utf-8"),
    "/assets/benchmark-workflow.js": ("benchmark-workflow.js", "text/javascript; charset=utf-8"),
    "/assets/benchmark-workflow.css": ("benchmark-workflow.css", "text/css; charset=utf-8"),
    # Studio workbench (preview): ES modules, vendored Preact + htm, no build step.
    "/studio": ("studio.html", "text/html; charset=utf-8"),
    "/video-retrieval-acceptance.html": (
        "video-retrieval-acceptance.html",
        "text/html; charset=utf-8",
    ),
    "/video-retrieval-acceptance.js": (
        "video-retrieval-acceptance.js",
        "text/javascript; charset=utf-8",
    ),
    "/proxy-space": ("proxy-space.html", "text/html; charset=utf-8"),
    "/assets/proxy-space.css": ("proxy-space.css", "text/css; charset=utf-8"),
    "/assets/proxy-space.js": ("proxy-space.js", "text/javascript; charset=utf-8"),
    "/assets/studio.css": ("studio.css", "text/css; charset=utf-8"),
    "/assets/studio/main.js": ("studio/main.js", "text/javascript; charset=utf-8"),
    "/assets/studio/source-inventory.js": (
        "studio/source-inventory.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/saved-observations.js": (
        "studio/saved-observations.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/observation-generation.js": (
        "studio/observation-generation.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/source-filmstrip.js": (
        "studio/source-filmstrip.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/api.js": ("studio/api.js", "text/javascript; charset=utf-8"),
    "/assets/studio/manual-selection.js": (
        "studio/manual-selection.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/works.js": ("studio/works.js", "text/javascript; charset=utf-8"),
    "/assets/studio/hub.js": ("studio/hub.js", "text/javascript; charset=utf-8"),
    "/assets/studio/effects.js": ("studio/effects.js", "text/javascript; charset=utf-8"),
    "/assets/studio/shot-review.js": ("studio/shot-review.js", "text/javascript; charset=utf-8"),
    "/assets/studio/align-shot.js": ("studio/align-shot.js", "text/javascript; charset=utf-8"),
    "/assets/studio/direction.js": ("studio/direction.js", "text/javascript; charset=utf-8"),
    "/assets/studio/reasoning.js": ("studio/reasoning.js", "text/javascript; charset=utf-8"),
    "/assets/studio/waveform.js": ("studio/waveform.js", "text/javascript; charset=utf-8"),
    "/assets/studio/audio-preview-graph.js": (
        "studio/audio-preview-graph.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/audio-ducking-processor.js": (
        "studio/audio-ducking-processor.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/planning.js": ("studio/planning.js", "text/javascript; charset=utf-8"),
    "/assets/studio/script_visual.js": (
        "studio/script_visual.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/script-first.js": ("studio/script-first.js", "text/javascript; charset=utf-8"),
    "/assets/studio/script_assembly.js": (
        "studio/script_assembly.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/script_fill.js": ("studio/script_fill.js", "text/javascript; charset=utf-8"),
    "/assets/studio/script_drafts.js": (
        "studio/script_drafts.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/proposal.js": ("studio/proposal.js", "text/javascript; charset=utf-8"),
    "/assets/studio/activity.js": ("studio/activity.js", "text/javascript; charset=utf-8"),
    "/assets/studio/subtitles.js": ("studio/subtitles.js", "text/javascript; charset=utf-8"),
    "/assets/studio/word_highlights.js": (
        "studio/word_highlights.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/brief_sentence.js": (
        "studio/brief_sentence.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/knowledge.js": ("studio/knowledge.js", "text/javascript; charset=utf-8"),
    "/assets/studio/narration_drafts.js": (
        "studio/narration_drafts.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/edit.js": ("studio/edit.js", "text/javascript; charset=utf-8"),
    "/assets/studio/structure_feedback.js": (
        "studio/structure_feedback.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/multitrack.js": ("studio/multitrack.js", "text/javascript; charset=utf-8"),
    "/assets/studio/clip_drafts.js": ("studio/clip_drafts.js", "text/javascript; charset=utf-8"),
    "/assets/studio/clipedit.js": ("studio/clipedit.js", "text/javascript; charset=utf-8"),
    "/assets/studio/timeline_companions.js": (
        "studio/timeline_companions.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/chapter_cards.js": (
        "studio/chapter_cards.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/overlays.js": ("studio/overlays.js", "text/javascript; charset=utf-8"),
    "/assets/studio/narration_ai.js": ("studio/narration_ai.js", "text/javascript; charset=utf-8"),
    "/assets/studio/audio.js": ("studio/audio.js", "text/javascript; charset=utf-8"),
    "/assets/studio/music_sketches.js": (
        "studio/music_sketches.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/crosscut.js": ("studio/crosscut.js", "text/javascript; charset=utf-8"),
    "/assets/studio/crosscut_bridge.js": (
        "studio/crosscut_bridge.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/crosscut_drafts.js": (
        "studio/crosscut_drafts.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/time-review.js": ("studio/time-review.js", "text/javascript; charset=utf-8"),
    "/assets/studio/dialogue.js": ("studio/dialogue.js", "text/javascript; charset=utf-8"),
    "/assets/studio/time-location.js": (
        "studio/time-location.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/action-review.js": (
        "studio/action-review.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/basket.js": ("studio/basket.js", "text/javascript; charset=utf-8"),
    "/assets/studio/proxy-batch.js": ("studio/proxy-batch.js", "text/javascript; charset=utf-8"),
    "/assets/studio/panel-layout.js": ("studio/panel-layout.js", "text/javascript; charset=utf-8"),
    "/assets/studio/search-detail-check.js": (
        "studio/search-detail-check.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/search-review.js": (
        "studio/search-review.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/media-preparation.js": (
        "studio/media-preparation.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/analysis.js": ("studio/analysis.js", "text/javascript; charset=utf-8"),
    "/assets/studio/batch-analysis.js": (
        "studio/batch-analysis.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/analysis_flow.js": (
        "studio/analysis_flow.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/guidance.js": ("studio/guidance.js", "text/javascript; charset=utf-8"),
    "/assets/studio/asr_flow.js": ("studio/asr_flow.js", "text/javascript; charset=utf-8"),
    "/assets/studio/shot-boundaries.js": (
        "studio/shot-boundaries.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/frame-text.js": ("studio/frame-text.js", "text/javascript; charset=utf-8"),
    "/assets/studio/recordings.js": ("studio/recordings.js", "text/javascript; charset=utf-8"),
    "/assets/studio/publish.js": ("studio/publish.js", "text/javascript; charset=utf-8"),
    "/assets/studio/platform_specs.js": (
        "studio/platform_specs.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/publish_drafts.js": (
        "studio/publish_drafts.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/package_batches.js": (
        "studio/package_batches.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/ad_batches.js": ("studio/ad_batches.js", "text/javascript; charset=utf-8"),
    "/assets/studio/publication_form.js": (
        "studio/publication_form.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/publication_feedback.js": (
        "studio/publication_feedback.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/studio/enterprise.js": ("studio/enterprise.js", "text/javascript; charset=utf-8"),
    "/assets/studio/preview.js": ("studio/preview.js", "text/javascript; charset=utf-8"),
    "/assets/vendor/preact.module.js": (
        "vendor/preact.module.js",
        "text/javascript; charset=utf-8",
    ),
    "/assets/vendor/hooks.module.js": ("vendor/hooks.module.js", "text/javascript; charset=utf-8"),
    "/assets/vendor/htm.module.js": ("vendor/htm.module.js", "text/javascript; charset=utf-8"),
}


def _batch_route(path: str) -> tuple[str, str | None] | None:
    prefix = "/api/creation/"
    if not path.startswith(prefix):
        return None
    route, separator, tail = path[len(prefix) :].partition("/")
    if route in {"package-batches", "ad-batches"}:
        return route.replace("-", "_"), tail if separator else None
    return None


def _query(path: str) -> dict[str, str]:
    values = parse_qs(urlparse(path).query, keep_blank_values=True, max_num_fields=16)
    if any(len(items) != 1 for items in values.values()):
        raise ValueError("Duplicate parameter")
    return {key: items[0] for key, items in values.items()}


def resolve_project(repository: Path, value: str) -> Path:
    project = Path(value)
    if not project.is_absolute():
        project = repository / project
    project = project.resolve()
    if not project.is_relative_to(repository.resolve()):
        raise AppError("input.project", "项目必须位于当前仓库内。", ExitCode.INPUT)
    database = project / "timeline.sqlite3"
    if not database.resolve().is_relative_to(repository.resolve()):
        raise AppError("input.project", "项目数据库必须位于当前仓库内。", ExitCode.INPUT)
    if not database.is_file():
        raise AppError("input.project", "这个目录没有已分析的项目数据库。", ExitCode.INPUT)
    return project


def discover_projects(repository: Path) -> list[dict[str, str]]:
    artifacts = repository / "artifacts"
    if not artifacts.is_dir():
        return []
    projects = []
    for database in sorted(artifacts.glob("*/timeline.sqlite3")):
        directory = database.parent.resolve()
        if directory.is_relative_to(repository.resolve()) and database.resolve().is_relative_to(
            repository.resolve()
        ):
            projects.append(
                {"path": directory.relative_to(repository).as_posix(), "name": directory.name}
            )
    return projects


def error_status(error: AppError) -> int:
    if error.code == "creation.not_found":
        return 404
    if error.code in {
        "input.evidence",
        "storage.run_missing",
        "storage.run_not_found",
        "input.preparation_job",
        "asr.run_missing",
        "asr.words_not_found",
        "asr.task_not_found",
        "analysis.job_not_found",
    }:
        return 404
    return {
        ExitCode.INPUT: 400,
        ExitCode.ENVIRONMENT: 503,
        ExitCode.PROVIDER: 502,
        ExitCode.STORAGE: 409,
        ExitCode.BENCHMARK: 422,
        ExitCode.BUDGET: 402,
        ExitCode.CANCELLED: 409,
    }.get(error.exit_code, 500)


class WorkspaceServer(ThreadingHTTPServer):
    # Studio imports many modules at once; Python 3.13's default backlog is only five.
    request_queue_size = 128
    creation_jobs: CreationJobs
    creation_reasoning: CreationReasoningService
    preparation_jobs: MediaPreparationJobs
    analysis_jobs: AnalysisJobs
    asr_words_jobs: AsrWordsJobs
    benchmark_workflows: BenchmarkWorkflows

    def server_close(self) -> None:
        jobs = getattr(self, "preparation_jobs", None)
        if jobs is not None:
            jobs.close()
        analyses = getattr(self, "analysis_jobs", None)
        if analyses is not None:
            analyses.close()
        words = getattr(self, "asr_words_jobs", None)
        if words is not None:
            words.close()
        workflows = getattr(self, "benchmark_workflows", None)
        if workflows is not None:
            workflows.close()
        creations = getattr(self, "creation_jobs", None)
        if creations is not None:
            creations.close()
        super().server_close()

    def server_bind(self) -> None:
        # Windows SO_REUSEADDR permits two live listeners on the same endpoint.
        # Use exclusive ownership so a stale preview cannot serve the new URL.
        if os.name == "nt":
            self.allow_reuse_address = False
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


class InspectionHandler(BaseHTTPRequestHandler):
    runtime_identity: dict[str, str]
    static_assets: dict[str, tuple[bytes, str]]
    knowledge_web: KnowledgeWeb
    # (source sha256, startUs, endUs, buckets) -> peaks; display only, bounded, per process.
    waveform_cache: ClassVar[dict[tuple[str, int, int, int], list[float] | None]] = {}
    repository = Path.cwd()
    media_cache = VerifiedMediaCache()
    creation_jobs: CreationJobs
    creation_reasoning: CreationReasoningService
    preparation_jobs: MediaPreparationJobs
    analysis_jobs: AnalysisJobs
    asr_words_jobs: AsrWordsJobs
    benchmark_workflows: BenchmarkWorkflows
    source_inventory_lock: Lock

    def log_message(self, format: str, *args: object) -> None:
        return

    def _headers(
        self, status: int, length: int, content_type: str, policy: str | None = None
    ) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(length))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header(
            "Content-Security-Policy",
            policy
            or "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' data:; media-src 'self'; object-src 'none'; "
            "frame-ancestors 'none'; base-uri 'none'",
        )

    def _send(self, status: int, body: bytes, content_type: str) -> None:
        self._headers(status, len(body), content_type)
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, payload: dict[str, object]) -> None:
        self._send(
            status,
            json.dumps(payload, ensure_ascii=False, allow_nan=False).encode(),
            "application/json; charset=utf-8",
        )

    def _attachment(self, body: bytes, content_type: str, filename: str) -> None:
        self._headers(200, len(body), content_type)
        self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _require(self, feature: str) -> None:
        from gamingcreator.application.entitlements import EntitlementError, require

        try:
            require(self.creation_jobs.entitlement_selection(), feature)
        except EntitlementError as error:
            raise AppError("entitlement.denied", str(error), ExitCode.INPUT) from error

    def _sandbox_write(self, value: object, publish_id: str | None) -> dict[str, object]:
        from gamingcreator.infrastructure.sandbox_publisher import SandboxPublisher

        keys = {"packageJobId", "expectedState" if publish_id else "target"}
        if (
            type(value) is not dict
            or set(value) != keys
            or any(type(field) is not str for field in value.values())
            or not re.fullmatch("[0-9a-f]{32}", value["packageJobId"])
        ):
            raise AppError("publish.input", "请核对平台包和模拟操作。", ExitCode.INPUT)
        package_id = value["packageJobId"]
        publisher = SandboxPublisher(self.repository)
        # Entitlement, reviewers and brand rules can change after submission.
        # Recheck them and the actual files under the same lock used by their writers.
        with self.creation_jobs.root_writer():
            self._require("sandboxPublish")
            try:
                blockers = self.creation_jobs.publish_blockers(package_id)
                if blockers:
                    raise AppError("publish.review_required", " ".join(blockers), ExitCode.INPUT)
                package = self.creation_jobs.package(package_id)
            except (OSError, ValueError) as error:
                raise AppError(
                    "publish.package", "当前平台包或审核资料不可用，未推进。", ExitCode.INPUT
                ) from error
            try:
                if publish_id:
                    return publisher.advance(
                        publish_id, package_id, value["expectedState"], package
                    )
                return publisher.submit(package_id, package, value["target"])
            except (PermissionError, ValueError) as error:
                raise AppError("publish.refused", str(error), ExitCode.INPUT) from error
            except OSError as error:
                raise AppError(
                    "publish.status", "无法读取或保存本机模拟记录。", ExitCode.STORAGE
                ) from error

    def _beat_snap(self, value: object) -> dict[str, object]:
        """Preview shortening shots so cuts land on the selected BGM's beats (local, free)."""
        import asyncio

        from gamingcreator.application.beat_snap import snap_to_beats
        from gamingcreator.application.providers import CancellationContext
        from gamingcreator.application.timeline_commands import CommandError
        from gamingcreator.infrastructure.music_beats import analyze_track
        from gamingcreator.infrastructure.music_library import MusicLibrary

        keys = {"fps", "clips", "trackId", "trackReceiptSha256"}
        if not isinstance(value, dict) or set(value) - {"sources"} != keys:
            raise AppError("creation.beats", "需要镜头、帧率和配乐身份。", ExitCode.INPUT)
        try:
            track = MusicLibrary(self.repository).resolve(
                value["trackId"], value["trackReceiptSha256"]
            )
            grid = asyncio.run(
                analyze_track(self.repository, track, CancellationContext("beat-snap", 120))
            )
            preview = snap_to_beats(
                value["clips"],
                value["fps"],
                grid["beatsUs"],
                track.duration_us,
                sources=value.get("sources"),
            )
        except CommandError as error:
            raise AppError("creation.beats", str(error), ExitCode.INPUT) from error
        except ValueError as error:
            raise AppError("creation.beats", str(error), ExitCode.INPUT) from error
        return {
            **preview,
            "bpm": grid["bpm"],
            "confidence": grid["confidence"],
            "status": grid["status"],
        }

    def _activity_rules(self, value: object) -> dict[str, object]:
        import asyncio
        import base64
        import binascii

        from gamingcreator.application.activity_rules import extract_activity_rules
        from gamingcreator.application.providers import CancellationContext
        from gamingcreator.infrastructure.rule_sources import fetch_rule_page, read_rule_source

        if isinstance(value, dict) and set(value) == {"text"} and isinstance(value["text"], str):
            source: dict[str, object] = {"text": value["text"], "sourceKind": "pasted"}
        elif isinstance(value, dict) and set(value) == {"url"} and isinstance(value["url"], str):
            source = fetch_rule_page(value["url"])
        elif (
            isinstance(value, dict)
            and set(value) == {"fileName", "dataBase64"}
            and isinstance(value["fileName"], str)
            and isinstance(value["dataBase64"], str)
        ):
            try:
                data = base64.b64decode(value["dataBase64"], validate=True)
            except (binascii.Error, ValueError) as error:
                raise AppError("rules.input", "文件内容无效。", ExitCode.INPUT) from error
            source = asyncio.run(
                read_rule_source(
                    value["fileName"],
                    data,
                    self.repository / ".cache/workspace/rules",
                    CancellationContext("activity-rules", 120),
                )
            )
        else:
            raise AppError("rules.input", "请粘贴规则文字或选择一个文件。", ExitCode.INPUT)
        text = str(source["text"])
        try:
            result = extract_activity_rules(text)
        except ValueError as error:
            raise AppError("rules.input", str(error), ExitCode.INPUT) from error
        return {
            **result,
            "source": {k: v for k, v in source.items() if k != "text"} | {"characters": len(text)},
            "text": text[:20000],
        }

    def _knowledge_file(self, value: dict[str, object]) -> dict[str, object]:
        """An uploaded file as entry text, read locally; never cut short, OCR always labelled."""
        import asyncio
        import base64
        import binascii

        from gamingcreator.application.knowledge import LIMITS
        from gamingcreator.application.providers import CancellationContext
        from gamingcreator.infrastructure.rule_sources import read_rule_source

        name, data = value.get("fileName"), value.get("dataBase64")
        if not isinstance(name, str) or not isinstance(data, str):
            raise ValueError("请选择一个文件。")
        try:
            raw = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError("文件内容无效。") from error
        if name.lower().endswith(".docx"):
            from gamingcreator.infrastructure.narration_draft_import import _docx_text

            source: dict[str, object] = {"text": _docx_text(raw), "sourceKind": "document"}
        else:
            source = asyncio.run(
                read_rule_source(
                    name,
                    raw,
                    self.repository / ".cache/workspace/rules",
                    CancellationContext("knowledge-file", 120),
                )
            )
        text = str(source["text"]).replace("\r\n", "\n").replace("\r", "\n")
        if len(text) > LIMITS["text"] and not value.get("documentImport"):
            raise ValueError(
                f"文件读出 {len(text)} 字，超过单条 {LIMITS['text']} 字上限，请拆成几条导入。"
            )
        label = str(value.get("sourceLabel", ""))
        if source["sourceKind"] in ("image", "pdf"):
            label += "（文字由本机OCR识别，可能有错字）"
        if source.get("pagesRead") != source.get("pages"):
            label += f"（只读了前 {source['pagesRead']}/{source['pages']} 页）"
        rest = {k: v for k, v in value.items() if k not in ("fileName", "dataBase64")}
        return {**rest, "text": text, "sourceLabel": label}

    def _import_document(self, value: dict[str, object]) -> dict[str, object]:
        from gamingcreator.application.knowledge import current

        name = Path(str(value["fileName"])).name
        parsed = self._knowledge_file({**value, "sourceLabel": name[:130]})
        store = self.knowledge_web.store
        text = str(parsed["text"]).strip()
        if not text:
            raise ValueError("文件里没读到文字。")
        existing = {
            (e["source"]["label"], e["text"])
            for e in current(store.entries())
            if e["game"] == value["game"]
        }
        added = skipped = 0
        while text:
            end = min(len(text), 20000)
            if end < len(text):
                end = text.rfind("\n", 10000, end) if "\n" in text[10000:end] else end
            chunk, text = text[:end].strip(), text[end:].strip()
            if (parsed["sourceLabel"], chunk) in existing:
                skipped += 1
                continue
            title = chunk.splitlines()[0].lstrip("# *").strip()
            if not title or len(title) > 60:
                title = Path(name).stem[:80]
            store.add(
                {
                    "game": value["game"],
                    "title": title,
                    "text": chunk,
                    "sourceKind": "user",
                    "sourceLabel": parsed["sourceLabel"],
                }
            )
            added += 1
        return {"added": added, "skipped": skipped, "source": parsed["sourceLabel"]}

    def _register_music(self, value: object) -> dict[str, object]:
        """Register an uploaded music file; the license is the user's declaration, never verified."""
        import base64
        import binascii
        from uuid import uuid4

        from gamingcreator.application.providers import CancellationContext

        if type(value) is not dict or set(value) != {
            "fileName",
            "dataBase64",
            "title",
            "licenseStatus",
        }:
            raise ValueError("Expected file name, data, title and license declaration.")
        name, data, title, license_status = (
            value[k] for k in ("fileName", "dataBase64", "title", "licenseStatus")
        )
        if not all(isinstance(v, str) for v in (name, data, title, license_status)):
            raise ValueError("Music upload fields must be text.")
        if license_status not in ("user_declared", "unknown"):
            raise ValueError("License must be declared by the user or left unknown.")
        suffix = Path(name).suffix.lower()
        if suffix not in (".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac"):
            raise ValueError("请上传 wav、mp3、flac、ogg、m4a 或 aac 音频。")
        try:
            raw = base64.b64decode(data, validate=True)
        except (binascii.Error, ValueError) as error:
            raise ValueError("文件内容无效。") from error
        scratch = self.repository / ".cache/workspace/music-upload"
        scratch.mkdir(parents=True, exist_ok=True)
        source = scratch / (uuid4().hex + suffix)
        try:
            with source.open("xb") as writer:
                writer.write(raw)
            track = asyncio.run(
                MusicLibrary(self.repository).register(
                    source,
                    title.strip() or Path(name).stem,
                    f"工作台上传：{Path(name).name}",
                    license_status,
                    None,
                    CancellationContext("upload-music", 600),
                )
            )
        finally:
            source.unlink(missing_ok=True)
        return track.public()

    def _local_request(self) -> bool:
        host = self.headers.get("Host", "")
        hostname = urlparse("http://" + host).hostname
        origin = self.headers.get("Origin")
        return (
            hostname in {"127.0.0.1", "localhost"}
            and self.headers.get("Sec-Fetch-Site") != "cross-site"
            and (origin is None or origin == "http://" + host)
        )

    def _media(
        self, project: Path, run_id: str, evidence_id: str | None = None, proxy: bool = False
    ) -> None:
        resource = asyncio.run(registered_media(project, run_id, evidence_id))
        if not proxy:
            self._serve_media(resource)
            return
        from gamingcreator.infrastructure.proxy_media import load_proxy_receipt

        with proxy_lease(self.repository, resource.sha256, write=False):
            # Preview only: a missing or stale proxy is reported, never silently replaced.
            # Byte integrity is checked by MediaResource below, not by file size alone.
            receipt = load_proxy_receipt(self.repository, resource.sha256)
            if receipt is None:
                raise AppError(
                    "media.proxy_missing",
                    "这个录像还没有可用的编辑代理，请先运行 make-proxy（可批量）或工作台「批量生成编辑代理」。",
                    ExitCode.INPUT,
                )
            self._serve_media(
                MediaResource(Path(receipt["path"]), receipt["proxySha256"], "video/mp4")
            )

    def _waveform(self, project: Path, query: dict[str, str]) -> dict[str, object]:
        """Audio peaks of one registered recording range (Studio waveform lane, display only)."""
        if set(query) != {"project", "run", "startUs", "endUs", "buckets"}:
            raise ValueError("Expected project, run, startUs, endUs and buckets")
        start, end, buckets = (int(query[k]) for k in ("startUs", "endUs", "buckets"))
        resource = asyncio.run(registered_media(project, query["run"]))
        key = (resource.sha256, start, end, buckets)
        cache = type(self).waveform_cache
        if key not in cache:
            if len(cache) >= 512:
                cache.pop(next(iter(cache)))
            cache[key] = audio_peaks(self.repository, resource.path, start, end, buckets)
        peaks = cache[key]
        return {"audio": peaks is not None, "peaks": peaks or []}

    def _serve_media(
        self, resource: MediaResource, download: bool = False, filename: str = "creation.mp4"
    ) -> None:
        with self.media_cache.open(resource) as source:
            size = os.fstat(source.fileno()).st_size
            try:
                offset, length, partial = byte_range(self.headers.get("Range"), size)
            except ValueError:
                self._headers(416, 0, resource.content_type)
                self.send_header("Content-Range", f"bytes */{size}")
                self.end_headers()
                return
            self._headers(206 if partial else 200, length, resource.content_type)
            self.send_header("Accept-Ranges", "bytes")
            if download:
                disposition = f'attachment; filename="{filename}"'
                if isinstance(resource, package_jobs.PackageResource) and not filename.isascii():
                    disposition = (
                        f"attachment; filename=\"package.zip\"; filename*=UTF-8''{quote(filename)}"
                    )
                self.send_header("Content-Disposition", disposition)
            if partial:
                self.send_header("Content-Range", f"bytes {offset}-{offset + length - 1}/{size}")
            self.end_headers()
            if self.command == "HEAD":
                return
            source.seek(offset)
            remaining = length
            while remaining:
                chunk = source.read(min(256 * 1024, remaining))
                if not chunk:
                    break
                self.wfile.write(chunk)
                remaining -= len(chunk)

    def _discard_body(self, length: int) -> None:
        remaining = length if 0 < length <= DISCARD_LIMIT else 0
        while remaining > 0 and (chunk := self.rfile.read(min(65536, remaining))):
            remaining -= len(chunk)

    def do_HEAD(self) -> None:  # noqa: N802 - stdlib handler name
        self.do_GET()

    def _source_inventory(self, value: object) -> None:
        if (
            type(value) is not dict
            or set(value) != {"project", "runIds"}
            or type(value["project"]) is not str
            or not value["project"].strip()
            or type(value["runIds"]) is not list
            or not value["runIds"]
            or any(type(run) is not str or not run for run in value["runIds"])
            or len(set(value["runIds"])) != len(value["runIds"])
        ):
            raise ValueError("Expected a project and distinct registered runs.")
        project = resolve_project(self.repository, value["project"])
        if not self.source_inventory_lock.acquire(blocking=False):
            self._json(
                409, {"code": "inventory.busy", "message": "另一份素材盘点正在运行，请稍后再试。"}
            )
            return
        try:
            result = asyncio.run(project_inventory(project, self.repository, value["runIds"]))
        finally:
            self.source_inventory_lock.release()
        self._json(200, result)

    def do_POST(self) -> None:  # noqa: N802 - stdlib handler name
        try:
            if (
                self.headers.get("Transfer-Encoding") is not None
                or len(self.headers.get_all("Content-Length", [])) != 1
            ):
                raise ValueError("Expected a bounded JSON body.")
            length = int(self.headers["Content-Length"])
            path = urlparse(self.path).path
            body_limit = {
                "/api/studio/observation-generation": 147_456,
                "/api/studio/import-observations": 2_101_248,
                "/api/benchmark-step": 8_388_608,
                # A 10 MB rule file arrives base64-encoded inside JSON.
                "/api/creation/activity-rules": 14_680_064,
                # Campaign plans retain the checked rules and their source-line quotes.
                "/api/creation/plans": 1_048_576,
                # Multi-source direction includes every candidate plus the locked script.
                # The service separately checks the final 200,000-byte model input.
                "/api/creation/reasoning": 262_144,
                "/api/creation/packages": 131_072,
                # Four platform copies can each include a 5,000-character description.
                "/api/creation/package-batches": 524_288,
                "/api/creation/narration-draft-import": UPLOAD_LIMIT,
                "/api/knowledge": 14_680_064,
                # A music file of up to 30 MB arrives base64-encoded inside JSON.
                "/api/creation/music": 41_943_040,
                "/api/creation/overlay-assets": 11_534_336,
            }.get(path, 65536)
            # Socket read timeout prevents a partial body from retaining a handler indefinitely.
            self.connection.settimeout(10)
            # Read the bounded body before any rejection: closing a Windows socket with
            # unread request bytes can reset the connection before the 400/403 arrives
            # (WinError 10053, TD012). Oversized bodies are drained up to a fixed cap.
            if not 0 < length <= body_limit:
                self._discard_body(length)
                raise ValueError("Request is too large.")
            body = self.rfile.read(length)
            if len(body) != length:
                raise ValueError("Incomplete JSON body.")
            if self.headers.get_content_type() != "application/json":
                raise ValueError("Expected a bounded JSON body.")
            if not self._local_request():
                self._json(403, {"code": "input.origin", "message": "请从本机工作台访问。"})
                return
            path = urlparse(self.path).path
            batch_route = _batch_route(path)
            advance = re.fullmatch(r"/api/creation/publish/([a-f0-9]{32})/advance", path)
            if (
                path
                not in {
                    "/api/creation/works",
                    "/api/creation/work-name",
                    "/api/creation/reasoning",
                    "/api/creation/plans",
                    "/api/creation/manual-plans",
                    "/api/creation/renders",
                    "/api/creation/revisions",
                    "/api/creation/publications",
                    "/api/creation/publication-shot-recommendations",
                    "/api/creation/publication-feedback",
                    "/api/creation/packages",
                    "/api/creation/package-export",
                    "/api/creation/timeline-bundle",
                    "/api/creation/narrations",
                    "/api/creation/narration-cancel",
                    "/api/creation/narration-draft-import",
                    "/api/creation/subtitle-preview",
                    "/api/creation/draft-restore-preview",
                    "/api/creation/timeline-commands",
                    "/api/creation/beat-snap",
                    "/api/creation/ad-music-matches",
                    "/api/creation/brief-sentence",
                    "/api/creation/job-name",
                    "/api/creation/music",
                    "/api/creation/music-annotations",
                    "/api/creation/overlay-assets",
                    "/api/creation/activity-rules",
                    "/api/knowledge",
                    "/api/knowledge-web-preview",
                    "/api/creation/publish",
                    "/api/entitlement",
                    "/api/enterprise/team",
                    *TEMPLATE_ROUTES,
                    "/api/enterprise/review",
                    "/api/match-details",
                    "/api/draft-detail-query",
                    "/api/search-project",
                    "/api/script-visual-review",
                    "/api/studio/local-director",
                    "/api/match-project-details",
                    "/api/match-search-details",
                    "/api/studio/reuse-analysis",
                    "/api/studio/analysis-model",
                    "/api/prepare-media-batch",
                    "/api/cancel-media-preparation",
                    "/api/studio/local-picker",
                    "/api/studio/native-videos",
                    "/api/studio/projects",
                    "/api/studio/materials",
                    "/api/studio/source-inventory",
                    "/api/studio/import-observations",
                    "/api/studio/search-observations",
                    "/api/studio/observation-generation",
                    "/api/benchmark-workflows",
                    "/api/benchmark-step",
                    "/api/detect-shots",
                    "/api/ocr-frames",
                    "/api/ocr-region",
                    "/api/make-proxy-batch",
                    "/api/reclaim-proxy",
                    "/api/knowledge-import",
                    "/api/asr-words",
                    "/api/asr-words-cancel",
                    "/api/analyze",
                    "/api/analyze-reuse",
                    "/api/analyze-gap",
                    "/api/analyze-cancel",
                    "/api/analyze-batch",
                    "/api/analyze-batch-cancel",
                }
                and batch_route is None
                and advance is None
            ):
                self._json(404, {"code": "input.route", "message": "没有这个操作。"})
                return

            def unique(pairs: list[tuple[str, object]]) -> dict[str, object]:
                result: dict[str, object] = {}
                for key, value in pairs:
                    if key in result:
                        raise ValueError("Duplicate request field.")
                    result[key] = value
                return result

            value = json.loads(body, object_pairs_hook=unique)
            if path == "/api/asr-words":
                if type(value) is not dict:
                    raise ValueError("Expected asr-words fields.")
                self._json(202, self.asr_words_jobs.submit(value))
                return
            if path == "/api/asr-words-cancel":
                if (
                    type(value) is not dict
                    or set(value) != {"projectId", "taskId"}
                    or any(type(value[key]) is not str or not value[key] for key in value)
                ):
                    raise ValueError("Expected asr-words cancellation identity.")
                self._json(200, self.asr_words_jobs.cancel(value["projectId"], value["taskId"]))
                return
            if path == "/api/analyze":
                if type(value) is not dict:
                    raise ValueError("Expected analysis fields.")
                if "recoveryQuoteSha256" in value and self.headers.get("Origin") is None:
                    self._json(
                        403, {"code": "input.origin", "message": "请在本机工作台确认接续分析。"}
                    )
                    return
                self._json(202, self.analysis_jobs.submit(value))
                return
            if path == "/api/analyze-reuse":
                self._json(202, self.analysis_jobs.submit_window_reuse(value))
                return
            if path == "/api/analyze-gap":
                if self.headers.get("Origin") is None:
                    self._json(
                        403, {"code": "input.origin", "message": "请在本机工作台确认补分析。"}
                    )
                    return
                self._json(202, self.analysis_jobs.submit_gap(value))
                return
            if path in {"/api/analyze-batch", "/api/analyze-batch-cancel"}:
                if self.headers.get("Origin") is None:
                    self._json(
                        403, {"code": "input.origin", "message": "请在本机工作台确认批量分析。"}
                    )
                    return
                if path == "/api/analyze-batch":
                    self._json(202, self.analysis_jobs.submit_batch(value))
                else:
                    if (
                        type(value) is not dict
                        or set(value) != {"project", "batch"}
                        or any(type(item) is not str or not item for item in value.values())
                    ):
                        raise ValueError("Expected exact batch cancellation identity.")
                    self._json(
                        200, self.analysis_jobs.cancel_batch(value["project"], value["batch"])
                    )
                return
            if path == "/api/analyze-cancel":
                if (
                    type(value) is not dict
                    or set(value) != {"project", "job"}
                    or any(type(item) is not str or not item for item in value.values())
                ):
                    raise ValueError("Expected exact analysis cancellation identity.")
                self._json(200, self.analysis_jobs.cancel(value["project"], value["job"]))
                return
            if path == "/api/creation/works":
                if urlparse(self.path).query:
                    raise ValueError("Unexpected query.")
                self._json(200, works_post(self.creation_jobs, value))
                return
            if path == "/api/creation/work-name":
                if urlparse(self.path).query:
                    raise ValueError("Unexpected query.")
                self._json(200, work_name_post(self.creation_jobs, value))
                return
            if path == "/api/creation/overlay-assets":
                if urlparse(self.path).query:
                    raise ValueError("Unexpected query.")
                self._json(200, register_asset(OverlayAssetLibrary(self.repository), value))
                return
            if path == "/api/creation/reasoning":
                if urlparse(self.path).query:
                    raise ValueError("Unexpected query.")
                self._json(200, reasoning_post(self.creation_reasoning, value))
                return
            if path == "/api/creation/publication-feedback":
                from gamingcreator.ui import publication_feedback

                if urlparse(self.path).query:
                    raise ValueError("Unexpected query.")
                self._json(200, publication_feedback.record(self.creation_jobs, value))
                return
            if path == "/api/creation/job-name":
                if not isinstance(value, dict) or set(value) != {"jobId", "name"}:
                    raise ValueError("Expected job and name")
                self._json(200, self.creation_jobs.set_name(value["jobId"], value["name"]))
                return
            if path == "/api/creation/activity-rules":
                self._require("activityRules")
                self._json(200, self._activity_rules(value))
                return
            if path == "/api/enterprise/team":
                if not isinstance(value, dict) or set(value) - {"expectedTeamSha256"} != {
                    "projectId",
                    "team",
                    "actor",
                }:
                    raise ValueError("Expected project, team and acting member")
                team = self.creation_jobs.set_team(
                    value["projectId"],
                    value["team"],
                    value["actor"],
                    expected=value.get("expectedTeamSha256"),
                )
                self._json(
                    200,
                    self.creation_jobs.team_snapshot(team)
                    if "expectedTeamSha256" in value
                    else team,
                )
                return
            if path in TEMPLATE_ROUTES:
                if not isinstance(value, dict):
                    raise ValueError("品牌模板请求字段无效。")
                self._json(200, save_template(self.creation_jobs, value, TEMPLATE_ROUTES[path]))
                return
            if path == "/api/enterprise/review":
                if not isinstance(value, dict) or set(value) - {"reviewToken"} != {
                    "packageJobId",
                    "actor",
                    "action",
                    "comment",
                }:
                    raise ValueError("Expected package, member, action and comment")
                if type(value.get("reviewToken")) is not str or not re.fullmatch(
                    "[a-f0-9]{64}", value["reviewToken"]
                ):
                    raise AppError(
                        "enterprise.review",
                        "审核版本缺失或无效，请刷新页面后重新核对。",
                        ExitCode.INPUT,
                    )
                self._json(
                    200,
                    self.creation_jobs.review(
                        str(value["packageJobId"]),
                        value["actor"],
                        value["action"],
                        value["comment"],
                        expected=value["reviewToken"],
                    ),
                )
                return
            if path == "/api/entitlement":
                if not isinstance(value, dict) or set(value) != {"plan"}:
                    raise ValueError("Expected plan")
                self._json(200, self.creation_jobs.select_plan(value["plan"]))
                return
            if path == "/api/creation/publish" or advance:
                if urlparse(self.path).query:
                    raise ValueError("Unexpected publish parameters")
                self._json(200, self._sandbox_write(value, advance.group(1) if advance else None))
                return
            if path in {"/api/knowledge", "/api/knowledge-web-preview"}:
                try:
                    if path == "/api/knowledge-web-preview":
                        if (
                            isinstance(value, dict)
                            and set(value) == {"game", "topic"}
                            and all(isinstance(v, str) for v in value.values())
                        ):
                            result = self.knowledge_web.search(value["game"], value["topic"])
                        else:
                            result = self.knowledge_web.preview(value)
                    elif (
                        isinstance(value, dict)
                        and set(value) == {"game", "fileName", "dataBase64", "documentImport"}
                        and value["documentImport"] is True
                    ):
                        result = self._import_document(value)
                    elif isinstance(value, dict) and "webPreviewId" in value:
                        result = self.knowledge_web.save(value)
                    else:
                        if isinstance(value, dict) and "dataBase64" in value:
                            value = self._knowledge_file(value)
                        result = self.knowledge_web.store.add(value)
                    self._json(200, result)
                except ValueError as error:
                    raise AppError("knowledge.input", str(error), ExitCode.INPUT) from error
                return
            if path == "/api/creation/music":
                self._json(200, self._register_music(value))
                return
            if path == "/api/knowledge-import":
                from gamingcreator.infrastructure.knowledge_import import (
                    import_knowledge_directory,
                )
                from gamingcreator.infrastructure.knowledge_store import KnowledgeStore

                if type(value) is not dict:
                    raise ValueError("Expected knowledge import fields.")
                required = {"game", "directory", "sourceKind", "sourceLabel"}
                if not required <= set(value) <= required | {"includeMedia"}:
                    raise ValueError("Expected game, directory, sourceKind, sourceLabel.")
                if any(
                    type(value[key]) is not str
                    for key in ("game", "directory", "sourceKind", "sourceLabel")
                ):
                    raise ValueError("Knowledge import fields must be text.")
                include_media = value.get("includeMedia", False)
                if type(include_media) is not bool:
                    raise ValueError("includeMedia must be a boolean.")
                try:
                    report = asyncio.run(
                        import_knowledge_directory(
                            KnowledgeStore(self.repository),
                            game=value["game"],
                            directory=Path(value["directory"]),
                            source_kind=value["sourceKind"],
                            source_label=value["sourceLabel"],
                            include_media=include_media,
                            scratch=self.repository / ".cache/workspace/knowledge-import",
                        )
                    )
                except ValueError as error:
                    raise AppError("knowledge.import", str(error), ExitCode.INPUT) from error
                self._json(200, report)
                return
            if path == "/api/creation/brief-sentence":
                from gamingcreator.application.brief_sentence import parse_brief_sentence

                if not isinstance(value, dict) or set(value) - {"games"} != {"text"}:
                    raise AppError("creation.brief", "需要一句话需求。", ExitCode.INPUT)
                try:
                    self._json(200, parse_brief_sentence(value["text"], value.get("games")))
                except ValueError as error:
                    raise AppError("creation.brief", str(error), ExitCode.INPUT) from error
                return
            if path == "/api/creation/beat-snap":
                self._json(200, self._beat_snap(value))
                return
            if path == "/api/creation/ad-music-matches":
                from gamingcreator.ui.ad_music_matches import ad_music_matches

                self._json(200, asyncio.run(ad_music_matches(self.repository, value)))
                return
            if path == "/api/creation/music-annotations":
                from gamingcreator.infrastructure.music_annotations import save_annotation

                fields = {"moods", "energy", "dropUs"}
                if not isinstance(value, dict) or set(value) != fields | {
                    "trackId",
                    "trackReceiptSha256",
                    "expectedAnnotationSha256",
                }:
                    raise ValueError("需要曲目回执和完整标注字段。")
                track = MusicLibrary(self.repository).resolve(
                    value["trackId"], value["trackReceiptSha256"]
                )
                self._json(
                    200,
                    save_annotation(
                        track,
                        {key: value[key] for key in fields},
                        value["expectedAnnotationSha256"],
                    ),
                )
                return
            if path == "/api/creation/timeline-commands":
                from gamingcreator.application.timeline_commands import (
                    CommandError,
                    apply_timeline_command,
                )

                if not isinstance(value, dict) or set(value) != {"text", "fps", "clips"}:
                    raise ValueError("Expected command text, fps and clips")
                try:
                    preview = apply_timeline_command(value["text"], value["clips"], value["fps"])
                except CommandError as error:
                    raise AppError("creation.command", str(error), ExitCode.INPUT) from error
                self._json(200, preview)
                return
            if path == "/api/creation/draft-restore-preview":
                from gamingcreator.ui.creation_draft_restore import preview as restore_preview

                self._json(200, restore_preview(self.creation_jobs, value))
                return
            if path == "/api/creation/subtitle-preview":
                from gamingcreator.ui.subtitle_preview import preview as subtitle_preview

                self._json(200, subtitle_preview(self.creation_jobs, value))
                return
            if path == "/api/creation/publication-shot-recommendations":
                from gamingcreator.ui.publication_jobs import recommend_shots

                self._json(200, recommend_shots(self.creation_jobs, value))
                return
            if path == "/api/creation/package-export":
                if (
                    urlparse(self.path).query
                    or type(value) is not dict
                    or set(value) != {"projectId", "jobId"}
                    or any(type(field) is not str or not field for field in value.values())
                ):
                    raise ValueError("Expected project and package job IDs.")
                self._json(
                    200, package_jobs.export(self.creation_jobs, value["projectId"], value["jobId"])
                )
                return
            if path == "/api/creation/timeline-bundle":
                from gamingcreator.ui.timeline_handoff import ReferenceRender, timeline_bundle

                fields = {"projectId", "jobId", "planId", "expectedReceiptSha256", "size"}
                if (
                    urlparse(self.path).query
                    or not isinstance(value, dict)
                    or not fields | {"includeMusic"}
                    <= set(value)
                    <= fields | {"includeMusic", "render"}
                    or any(not isinstance(value[key], str) or not value[key] for key in fields)
                    or type(value["includeMusic"]) is not bool
                ):
                    raise ValueError("Expected saved timeline and bundle settings.")
                reference = None
                if "render" in value:
                    render = value["render"]
                    if (
                        not isinstance(render, dict)
                        or set(render) != {"jobId", "expectedReceiptSha256"}
                        or any(not isinstance(item, str) or not item for item in render.values())
                    ):
                        raise ValueError("Expected completed render and receipt identity.")
                    reference = ReferenceRender(render["jobId"], render["expectedReceiptSha256"])
                self._require("timelineExport")
                with (
                    timeline_bundle(
                        self.creation_jobs,
                        value["projectId"],
                        value["jobId"],
                        value["planId"],
                        value["expectedReceiptSha256"],
                        value["size"],
                        value["includeMusic"],
                        reference,
                    ) as (archive, filename),
                    archive.open("rb") as handle,
                ):
                    self._headers(200, archive.stat().st_size, "application/zip")
                    self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
                    self.end_headers()
                    try:
                        shutil.copyfileobj(handle, self.wfile, length=1024**2)
                    except (ConnectionError, TimeoutError):
                        return
                return
            if batch_route is not None:
                if urlparse(self.path).query:
                    raise ValueError("Unexpected batch query")
                name, tail = batch_route
                service = getattr(self.creation_jobs, name)
                if tail is None:
                    self._json(202, service.submit(value))
                    return
                if not isinstance(value, dict) or set(value) != {"projectId"}:
                    raise ValueError("Expected project identity")
                batch_id, separator, action = tail.partition("/")
                if not separator or action not in {"resume", "cancel"}:
                    raise ValueError("Unknown batch action")
                operation = getattr(service, action)
                self._json(200, operation(batch_id, value["projectId"]))
                return
            if path == "/api/creation/narration-cancel":
                if not isinstance(value, dict) or set(value) != {"jobId"}:
                    raise ValueError("Expected narration job identity")
                self._json(200, self.creation_jobs.cancel_narration(value["jobId"]))
                return
            if path == "/api/creation/narration-draft-import":
                if self.headers.get("Origin") is None:
                    self._json(403, {"code": "input.origin", "message": "请从工作台导入旁白稿。"})
                    return
                if (
                    not isinstance(value, dict)
                    or set(value) != {"filename", "dataBase64"}
                    or not isinstance(value["filename"], str)
                    or len(value["filename"]) > 512
                    or not isinstance(value["dataBase64"], str)
                ):
                    raise ValueError("请选择一个旁白稿文件。")
                self._json(
                    200,
                    asyncio.run(
                        read_narration_draft(
                            self.repository,
                            value["filename"],
                            value["dataBase64"],
                        )
                    ),
                )
                return
            if path == "/api/creation/manual-plans":
                if self.headers.get("Origin") is None:
                    self._json(403, {"code": "input.origin", "message": "请在工作台提交选段。"})
                    return
                try:
                    self._json(202, self.creation_jobs.submit_manual_plan(value))
                except ValueError as error:
                    self._json(
                        400, {"code": "creation.input", "message": str(error), "exitCode": 2}
                    )
                return
            if path in {
                "/api/creation/plans",
                "/api/creation/renders",
                "/api/creation/revisions",
                "/api/creation/publications",
                "/api/creation/packages",
                "/api/creation/narrations",
            }:
                kind = {
                    "plans": "plan",
                    "renders": "render",
                    "revisions": "revision",
                    "publications": "publication",
                    "packages": "package",
                    "narrations": "narration",
                }[path.rsplit("/", 1)[1]]
                try:
                    accepted = (
                        self.creation_jobs.submit(kind, value, interactive=True)
                        if kind == "revision"
                        else self.creation_jobs.submit(kind, value)
                    )
                except RevisionConflict as error:
                    self._json(
                        409,
                        {
                            "code": error.code,
                            "message": error.message,
                            "comparison": error.comparison,
                            "exitCode": int(error.exit_code),
                        },
                    )
                    return
                except ValueError as error:
                    # Creation checks explain themselves (e.g. a duplicate interval or narration
                    # longer than the output); say why instead of the generic request error.
                    self._json(
                        400,
                        {"code": "creation.input", "message": f"无法提交：{error}", "exitCode": 2},
                    )
                    return
                self._json(202, accepted)
                return
            if path in {"/api/benchmark-workflows", "/api/benchmark-step"}:
                if type(value) is not dict:
                    raise ValueError("Expected workflow fields.")
                payload = (
                    self.benchmark_workflows.create(value)
                    if path == "/api/benchmark-workflows"
                    else self.benchmark_workflows.submit(value)
                )
                self._json(201 if path == "/api/benchmark-workflows" else 202, payload)
                return
            if path in {
                "/api/studio/local-picker",
                "/api/studio/projects",
                "/api/studio/native-videos",
            }:
                if self.headers.get("Origin") is None:
                    self._json(
                        403, {"code": "input.origin", "message": "请从本机工作台打开选择窗口。"}
                    )
                    return
                if path == "/api/studio/projects":
                    self._json(201, asyncio.run(create_studio_project(self.repository, value)))
                elif path == "/api/studio/native-videos":
                    self._json(200, studio_native_videos(self.repository, value))
                else:
                    self._json(200, studio_video_locations(self.repository, value))
                return
            if path == "/api/studio/observation-generation":
                if len(self.headers.get_all("Origin", [])) != 1:
                    self._json(403, {"code": "input.origin", "message": "请从本机工作台操作。"})
                    return
                if type(value) is not dict or type(value.get("project")) is not str:
                    raise ValueError("Expected an observation operation.")
                project = resolve_project(self.repository, value["project"])
                self._json(200, asyncio.run(studio_observation_generation(project, value)))
                return
            if path == "/api/studio/search-observations":
                if (
                    type(value) is not dict
                    or set(value) - {"allCollections", "page"}
                    != {"project", "run", "collectionId", "collectionSha256", "conditions"}
                    or any(
                        type(value[key]) is not str or not value[key].strip()
                        for key in ("project", "run", "collectionId", "collectionSha256")
                    )
                ):
                    raise ValueError("Expected static search conditions and collection.")
                project = resolve_project(self.repository, value["project"])
                result = asyncio.run(
                    search_studio_observations(
                        project,
                        value["run"],
                        value["collectionId"],
                        value["collectionSha256"],
                        value["conditions"],
                        all_collections=value.get("allCollections", False),
                        page=value.get("page", 1),
                    )
                )
                self._json(200, result)
                return
            if path == "/api/studio/import-observations":
                if self.headers.get("Origin") is None:
                    self._json(403, {"code": "input.origin", "message": "请从本机工作台导入。"})
                    return
                if (
                    type(value) is not dict
                    or set(value) != {"project", "run", "collectionId", "declaration"}
                    or any(type(field) is not str or not field.strip() for field in value.values())
                ):
                    raise ValueError("Expected an observation declaration and scope.")
                project = resolve_project(self.repository, value["project"])
                result = asyncio.run(
                    import_studio_observations(
                        project, value["run"], value["collectionId"], value["declaration"]
                    )
                )
                self._json(200, result)
                return
            if path == "/api/studio/source-inventory":
                if self.headers.get("Origin") is None:
                    self._json(403, {"code": "input.origin", "message": "请从本机工作台盘点素材。"})
                    return
                self._source_inventory(value)
                return
            if path == "/api/studio/materials":
                if self.headers.get("Origin") is None:
                    self._json(403, {"code": "input.origin", "message": "请从本机工作台操作素材。"})
                    return
                if (
                    type(value) is dict
                    and set(value) == {"project", "batchId", "runId", "removed"}
                    and all(type(value[key]) is str for key in ("project", "batchId", "runId"))
                    and type(value["removed"]) is bool
                ):
                    project = preparation_project(self.repository, value["project"])
                    self._json(
                        200,
                        change_studio_import(
                            project, value["batchId"], value["runId"], value["removed"]
                        ),
                    )
                    return
                if (
                    type(value) is not dict
                    or set(value) != {"project", "sourceSha256", "removed"}
                    or type(value["project"]) is not str
                    or type(value["sourceSha256"]) is not str
                    or type(value["removed"]) is not bool
                ):
                    raise ValueError("Expected exact material visibility fields.")
                project = resolve_project(self.repository, value["project"])
                self._json(
                    200,
                    asyncio.run(
                        change_studio_material(project, value["sourceSha256"], value["removed"])
                    ),
                )
                return
            if path == "/api/studio/analysis-model":
                if type(value) is not dict:
                    raise ValueError("Expected model selection.")
                self._json(200, self.preparation_jobs.select_model(value))
                return
            if path == "/api/studio/reuse-analysis":
                from gamingcreator.infrastructure.project_reuse import refresh_prepared

                if (
                    type(value) is not dict
                    or set(value) != {"project"}
                    or type(value["project"]) is not str
                ):
                    raise ValueError("Expected project.")
                project = preparation_project(self.repository, value["project"])
                restored = asyncio.run(
                    refresh_prepared(project, self.repository.resolve() / "artifacts")
                )
                self._json(200, {"restored": restored})
                return
            if path == "/api/prepare-media-batch":
                if type(value) is not dict:
                    raise ValueError("Expected preparation fields.")
                self._json(202, self.preparation_jobs.submit(value))
                return
            if path == "/api/cancel-media-preparation":
                if (
                    type(value) is not dict
                    or set(value) != {"project", "job"}
                    or any(type(item) is not str for item in value.values())
                ):
                    raise ValueError("Expected exact cancellation identity.")
                self._json(200, self.preparation_jobs.cancel(value["project"], value["job"]))
                return
            if path == "/api/studio/local-director":
                from gamingcreator.ui.local_director import decide

                if self.headers.get("Origin") is None:
                    self._json(403, {"code": "input.origin", "message": "请从本机工作台访问。"})
                    return
                if not isinstance(value, dict) or not all(
                    isinstance(value.get(k), str) for k in ("project", "parent")
                ):
                    raise ValueError("Expected saved parent and project.")
                key = resolve_budget_key(
                    self.creation_jobs,
                    value["parent"],
                    value["project"],
                    self.creation_reasoning._prepared,
                )
                self._json(
                    200,
                    decide(
                        self.creation_jobs,
                        value,
                        key.removeprefix("work:") if key.startswith("work:") else None,
                    ),
                )
                return
            if path == "/api/script-visual-review":
                from gamingcreator.infrastructure.script_visual import (
                    DENSE_SAMPLING,
                    review_candidate,
                )

                cloud = (
                    isinstance(value, dict)
                    and value.get("model") == "qwen4-max"
                    and value.get("consent") is True
                )
                if cloud:
                    value = {k: v for k, v in value.items() if k not in ("model", "consent")}
                if (
                    not isinstance(value, dict)
                    or set(value) - {"sampling"}
                    != {"project", "searchId", "searchSha256", "candidateId"}
                    or ("sampling" in value and value["sampling"] != DENSE_SAMPLING)
                    or not all(isinstance(item, str) and item for item in value.values())
                ):
                    raise ValueError("Expected a saved ranking and one candidate.")
                project = resolve_project(self.repository, value["project"])
                review = asyncio.run(
                    review_candidate(
                        project,
                        value["searchId"],
                        value["searchSha256"],
                        value["candidateId"],
                        dense="sampling" in value,
                        **({"qwen_consent": True} if cloud else {}),
                    )
                )
                self._json(200, review)
                return
            if path == "/api/search-project":
                allowed = {
                    "project",
                    "runs",
                    "query",
                    "mode",
                    "top",
                    "detailProfile",
                    "includeScreenText",
                    "includeCandidateViews",
                }
                required = {"project", "runs", "query", "mode", "top"}
                if (
                    type(value) is not dict
                    or not required <= set(value) <= allowed
                    or (
                        "detailProfile" in value
                        and (
                            type(value["detailProfile"]) is not str
                            or value["detailProfile"] not in {"v1", "v2", "v3", "v4", "v5"}
                        )
                    )
                    or (
                        "includeScreenText" in value
                        and type(value["includeScreenText"]) is not bool
                    )
                    or (
                        "includeCandidateViews" in value
                        and type(value["includeCandidateViews"]) is not bool
                    )
                    or any(type(value[key]) is not str for key in ("project", "query", "mode"))
                    or type(value["runs"]) is not list
                    or not 1 <= len(value["runs"]) <= 100
                    or any(type(item) is not str for item in value["runs"])
                    or type(value["top"]) is not int
                    or not 1 <= value["top"] <= 100
                    or value["mode"] not in ("lexical", "semantic", "hybrid")
                ):
                    raise ValueError("Invalid project search fields.")
                project = resolve_project(self.repository, value["project"])
                self._json(
                    200,
                    asyncio.run(
                        project_search_payload(
                            project,
                            value["runs"],
                            value["query"],
                            self.repository,
                            mode=value["mode"],
                            top_k=value["top"],
                            project_reference=value["project"],
                            detail_profile=value.get("detailProfile"),
                            include_screen_text=bool(value.get("includeScreenText", False)),
                            include_candidate_views=value.get("includeCandidateViews", False),
                        )
                    ),
                )
                return
            if path == "/api/detect-shots":
                if (
                    type(value) is not dict
                    or set(value) != {"project", "run"}
                    or any(type(value[key]) is not str or not value[key] for key in value)
                ):
                    raise ValueError("Invalid shot detection request.")
                project = resolve_project(self.repository, value["project"])
                self._json(
                    200,
                    asyncio.run(
                        detect_shots_payload(
                            project,
                            value["run"],
                            self.repository,
                            FfmpegShotDetector(self.repository),
                            project_reference=value["project"],
                        )
                    ),
                )
                return
            if path == "/api/ocr-region":
                if (
                    not isinstance(value, dict)
                    or set(value) != {"project", "run", "startUs", "endUs"}
                    or not all(isinstance(value[k], str) for k in ("project", "run"))
                    or not all(type(value[k]) is int for k in ("startUs", "endUs"))
                    or not 0 <= value["startUs"] < value["endUs"]
                ):
                    raise ValueError("请选择有效的定位区间。")
                scratch = self.repository / ".cache" / "ocr-frames"
                report = asyncio.run(
                    build_run_ocr_report(
                        resolve_project(self.repository, value["project"]),
                        value["run"],
                        FfmpegFullResolutionFrames(self.repository),
                        WindowsOcrEngine(scratch),
                        scratch,
                        window_us=(value["startUs"], value["endUs"]),
                    )
                )
                self._json(200, {k: report[k] for k in ("runId", "sourceSha256", "frames")})
                return
            if path == "/api/ocr-frames":
                if (
                    type(value) is not dict
                    or set(value) - {"mediaProof"} != {"project", "run", "density"}
                    or any(type(value[key]) is not str or not value[key] for key in value)
                    or (
                        "mediaProof" in value
                        and not re.fullmatch(r"[a-f0-9]{64}", value["mediaProof"])
                    )
                    or value["density"] not in DENSITIES
                ):
                    raise ValueError("Invalid on-screen text request.")
                project = resolve_project(self.repository, value["project"])
                self._json(
                    200,
                    asyncio.run(
                        scan_frame_text_payload(
                            project,
                            value["run"],
                            self.repository,
                            FfmpegFullResolutionFrames(self.repository),
                            WindowsOcrEngine(self.repository / ".cache" / "ocr-frames"),
                            density=value["density"],
                            project_reference=value["project"],
                            media_proof=value.get("mediaProof"),
                        )
                    ),
                )
                return
            if path == "/api/reclaim-proxy":
                if (
                    type(value) is not dict
                    or set(value) != {"sourceSha256", "reclaimToken"}
                    or any(type(item) is not str for item in value.values())
                ):
                    raise ValueError("Expected one proxy identity and its inventory token.")
                self._json(
                    200,
                    reclaim_proxy(self.repository, value["sourceSha256"], value["reclaimToken"]),
                )
                return
            if path == "/api/make-proxy-batch":
                if type(value) is not dict:
                    raise ValueError("Expected proxy batch fields.")
                keys = set(value)
                if keys == {"project", "runs"}:
                    if type(value["project"]) is not str or not value["project"]:
                        raise ValueError("Invalid proxy batch project.")
                    if (
                        type(value["runs"]) is not list
                        or not value["runs"]
                        or len(value["runs"]) > 100
                        or any(type(item) is not str or not item for item in value["runs"])
                    ):
                        raise ValueError("Invalid proxy batch runs.")
                    runs = list(value["runs"])
                    all_eligible = False
                elif keys == {"project", "allEligible"}:
                    if (
                        type(value["project"]) is not str
                        or not value["project"]
                        or value["allEligible"] is not True
                    ):
                        raise ValueError("Invalid proxy batch allEligible request.")
                    runs = None
                    all_eligible = True
                else:
                    raise ValueError("Expected project with runs or allEligible.")
                project = resolve_project(self.repository, value["project"])
                from gamingcreator.infrastructure.proxy_batch import make_proxies_for_runs

                report = asyncio.run(
                    make_proxies_for_runs(
                        project,
                        self.repository,
                        None if all_eligible else runs,
                    )
                )
                self._json(200, {**report, "project": value["project"]})
                return
            if path == "/api/match-search-details":
                if (
                    type(value) is not dict
                    or set(value)
                    != {"project", "searchId", "searchSha256", "profile", "constraint"}
                    or any(
                        type(value[key]) is not str
                        for key in ("project", "searchId", "searchSha256", "profile")
                    )
                    or type(value["constraint"]) is not dict
                ):
                    raise ValueError("Invalid saved-search condition request.")
                project = resolve_project(self.repository, value["project"])
                self._json(
                    200,
                    asyncio.run(
                        search_detail_payload(
                            project,
                            value["searchId"],
                            value["searchSha256"],
                            json.dumps(value["constraint"], ensure_ascii=False, allow_nan=False),
                            profile=value["profile"],
                            project_reference=value["project"],
                        )
                    ),
                )
                return
            if path == "/api/match-project-details":
                if (
                    type(value) is not dict
                    or set(value)
                    != {
                        "project",
                        "runs",
                        "profile",
                        "constraint",
                        "limit",
                        "offset",
                        "status",
                        "snapshot",
                    }
                    or any(type(value[key]) is not str for key in ("project", "profile", "status"))
                    or type(value["runs"]) is not list
                    or not 1 <= len(value["runs"]) <= 100
                    or any(type(item) is not str for item in value["runs"])
                    or type(value["constraint"]) is not dict
                    or type(value["limit"]) is not int
                    or type(value["offset"]) is not int
                    or (value["snapshot"] is not None and type(value["snapshot"]) is not str)
                ):
                    raise ValueError("Invalid project detail query identity.")
                project = resolve_project(self.repository, value["project"])
                self._json(
                    200,
                    asyncio.run(
                        project_detail_payload(
                            project,
                            value["runs"],
                            json.dumps(value["constraint"], ensure_ascii=False, allow_nan=False),
                            profile=value["profile"],
                            limit=value["limit"],
                            offset=value["offset"],
                            status=value["status"],
                            snapshot=value["snapshot"],
                            project_reference=value["project"],
                        )
                    ),
                )
                return
            if path == "/api/draft-detail-query":
                if type(value) is not dict or set(value) != {"text"}:
                    raise ValueError("Invalid draft request fields.")
                self._json(200, draft_detail_query(value["text"]))
                return
            if (
                type(value) is not dict
                or set(value) != {"project", "run", "event", "profile", "constraint"}
                or any(
                    type(value[key]) is not str for key in ("project", "run", "event", "profile")
                )
                or type(value["constraint"]) is not dict
            ):
                raise ValueError("Invalid match request fields.")
            project = resolve_project(self.repository, value["project"])
            payload = asyncio.run(
                match_details(
                    project,
                    value["run"],
                    value["event"],
                    json.dumps(value["constraint"], ensure_ascii=False, allow_nan=False),
                    profile=value["profile"],
                )
            )
            self._json(200, payload)
        except AppError as error:
            self._json(
                error_status(error),
                {
                    "code": error.code,
                    "message": error.message,
                    "runId": error.run_id,
                    "exitCode": int(error.exit_code),
                },
            )
        except ConnectionError:
            return
        except (OSError, ValueError, RecursionError):
            self._json(
                400, {"code": "input.request", "message": "复合条件请求无效。", "exitCode": 2}
            )

    def do_GET(self) -> None:  # noqa: N802 - stdlib handler name
        try:
            if not self._local_request():
                self._json(403, {"code": "input.origin", "message": "请从本机工作台访问。"})
                return
            path = urlparse(self.path).path
            if path == "/api/creation/work-scope":
                query = _query(self.path)
                if set(query) != {"projectId", "jobId"}:
                    raise ValueError("Unexpected query.")
                self.creation_jobs.directory(query["jobId"])
                key = resolve_budget_key(
                    self.creation_jobs,
                    query["jobId"],
                    query["projectId"],
                    self.creation_reasoning._prepared,
                )
                self._json(200, {"workId": key[5:] if key.startswith("work:") else None})
                return
            if path == "/api/creation/works" or path.startswith("/api/creation/works/"):
                query = _query(self.path)
                if set(query) != {"projectId"}:
                    raise ValueError("Unexpected query.")
                work_id = (
                    path.removeprefix("/api/creation/works/")
                    if path != "/api/creation/works"
                    else None
                )
                self._json(200, works_get(self.creation_jobs, query["projectId"], work_id))
                return
            if path == "/api/creation/reasoning/config":
                if urlparse(self.path).query:
                    raise ValueError("Unexpected query.")
                self._json(200, reasoning_config())
                return
            if path in self.static_assets:
                content, mime = self.static_assets[path]
                self._send(200, content, mime)
                return
            if path == "/api/studio/saved-observations":
                query = _query(self.path)
                if (
                    set(query) != {"project", "run", "startUs", "endUs"}
                    or not query["project"].strip()
                    or not query["run"]
                    or any(
                        not (value.isascii() and value.isdecimal() and len(value) <= 16)
                        for value in (query["startUs"], query["endUs"])
                    )
                ):
                    raise ValueError("Expected a registered run and source time range.")
                project = resolve_project(self.repository, query["project"])
                result = asyncio.run(
                    studio_static_observations(
                        project, query["run"], int(query["startUs"]), int(query["endUs"])
                    )
                )
                self._json(200, result)
                return
            if path in {"/api/proxy-space", "/api/proxy-space.json", "/api/proxy-space.csv"}:
                if urlparse(self.path).query:
                    raise ValueError("Unexpected query.")
                document = proxy_space_document(self.repository)
                if path == "/api/proxy-space.csv":
                    self._attachment(
                        ("\ufeff" + proxy_space_csv(document)).encode(),
                        "text/csv; charset=utf-8",
                        "proxy-space.csv",
                    )
                    return
                payload = json.dumps(document, ensure_ascii=False, allow_nan=False).encode()
                if path == "/api/proxy-space.json":
                    self._attachment(payload, "application/json; charset=utf-8", "proxy-space.json")
                    return
                self._send(200, payload, "application/json; charset=utf-8")
                return
            if path == "/api/asr-words":
                query = _query(self.path)
                if set(query) == {"projectId", "taskId"}:
                    self._json(200, self.asr_words_jobs.get(query["projectId"], query["taskId"]))
                    return
                if set(query) != {"projectId", "runId", "resultHash"}:
                    raise ValueError("Unexpected query.")
                project = resolve_project(self.repository, query["projectId"])
                self._json(
                    200,
                    asyncio.run(
                        load_asr_words_projection(
                            project,
                            query["runId"],
                            query["resultHash"],
                        )
                    ),
                )
                return
            if path == "/api/analyze-batch":
                query = _query(self.path)
                if set(query) == {"project", "batch"}:
                    self._json(200, self.analysis_jobs.get_batch(query["project"], query["batch"]))
                elif set(query) == {"project"}:
                    self._json(200, self.analysis_jobs.get_batch_for_project(query["project"]))
                else:
                    raise ValueError("Expected analysis batch identity.")
                return
            if path == "/api/analyze-recovery":
                query = _query(self.path)
                if set(query) != {"project", "run"}:
                    raise ValueError("Expected recovery project and run.")
                self._json(200, self.analysis_jobs.recovery_quote(query["project"], query["run"]))
                return
            if path == "/api/analyze-gap":
                query = _query(self.path)
                if set(query) != {"project", "run"}:
                    raise ValueError("Expected gap repair project and run.")
                self._json(200, self.analysis_jobs.gap_state(query["project"], query["run"]))
                return
            if path == "/api/analyze-reuse":
                query = _query(self.path)
                if set(query) != {"project", "run"}:
                    raise ValueError("Expected reuse project and run.")
                self._json(
                    200, self.analysis_jobs.window_reuse_quote(query["project"], query["run"])
                )
                return
            if path == "/api/analyze":
                query = _query(self.path)
                if set(query) == {"project", "job"}:
                    self._json(200, self.analysis_jobs.get(query["project"], query["job"]))
                    return
                if set(query) == {"project", "run"}:
                    self._json(200, self.analysis_jobs.get_for_run(query["project"], query["run"]))
                    return
                raise ValueError("Expected analysis identity.")
            if path == "/api/asr-models":
                if urlparse(self.path).query:
                    raise ValueError("Unexpected query.")
                self._json(200, pinned_asr_catalog(self.repository))
                return
            if path == "/api/health":
                self._json(
                    200,
                    {
                        "application": "gamingcreator-workspace",
                        "apiVersion": 1,
                        "capabilities": [
                            "creation-workspace-v1",
                            "media-preparation-v1",
                            "analysis-resume-v1",
                            "benchmark-workflow-v1",
                            "benchmark-bind-options-v1",
                            "project-detail-query-v1",
                            "search-detail-query-v1",
                            "saved-detail-retrieval-v1",
                            "saved-detail-actor-semantics-v1",
                            "saved-detail-grouped-ranking-v1",
                            "detail-temporal-json-v1",
                            "acceptance-readiness-v1",
                            "acceptance-readiness-inert-v1",
                            "coverage-gap-report-v1",
                            "shot-boundaries-v1",
                            *(["frame-text-v1"] if sys.platform == "win32" else []),
                        ],
                        "repository": str(self.repository.resolve()),
                        "pid": os.getpid(),
                        "parentPid": os.getppid(),
                        "runtimeIdentity": self.runtime_identity,
                    },
                )
                return
            if path == "/api/projects":
                self._json(200, {"projects": discover_projects(self.repository)})
                return
            query = _query(self.path)
            if path == "/api/studio/project-locations":
                if set(query) - {"folder"}:
                    raise ValueError("Expected a project location.")
                self._json(
                    200, studio_project_locations(self.repository, query.get("folder", "artifacts"))
                )
                return
            if path.startswith("/api/creation/overlay-assets/") and path.endswith("/image"):
                if set(query) != {"receipt"}:
                    raise ValueError("Expected overlay receipt.")
                asset = OverlayAssetLibrary(self.repository).resolve(
                    path.removeprefix("/api/creation/overlay-assets/").removesuffix("/image"),
                    query["receipt"],
                )
                mime = "image/gif" if asset.path.suffix == ".gif" else "image/png"
                self._serve_media(MediaResource(asset.path, asset.sprite_sha256, mime))
                return
            if path.startswith("/api/creation/music/") and path.endswith("/audio"):
                if set(query) != {"receipt"}:
                    raise ValueError("Expected music receipt")
                track = MusicLibrary(self.repository).resolve(
                    path.removeprefix("/api/creation/music/").removesuffix("/audio"),
                    query["receipt"],
                )
                kind = mimetypes.guess_type(track.path.name)[0] or "application/octet-stream"
                self._serve_media(MediaResource(track.path, track.sha256, kind))
                return
            if path == "/api/creation/music":
                if query:
                    raise ValueError("Music catalog accepts no parameters")
                self._json(200, MusicLibrary(self.repository).catalog())
                return
            if path == "/api/creation/voices":
                if query:
                    raise ValueError("Unexpected local voice query")
                self._json(200, self.creation_jobs.voices())
                return
            if path == "/api/creation/platform-profiles":
                from gamingcreator.ui.package_jobs import profiles

                if query:
                    raise ValueError("Unexpected profile query")
                self._json(200, profiles())
                return
            if path == "/api/knowledge":
                from gamingcreator.application.knowledge import (
                    citation_versions,
                    compare_entries,
                    history,
                    planning_knowledge,
                    search,
                )
                from gamingcreator.infrastructure.knowledge_store import KnowledgeStore

                store = KnowledgeStore(self.repository)
                if set(query) == {"citation"}:
                    entries, incomplete = store.citation_entries(query["citation"])
                    result = citation_versions(entries, query["citation"])
                    self._json(200, {**result, "incomplete": incomplete})
                    return
                entries = store.entries()
                if set(query) == {"game", "planning"}:
                    game, terms = query["game"], query["planning"]
                    self._json(
                        200,
                        {
                            "game": game,
                            "query": terms,
                            "entries": planning_knowledge(entries, game, (), terms),
                        },
                    )
                    return
                if set(query) == {"before", "after"}:
                    self._json(200, compare_entries(entries, query["before"], query["after"]))
                    return
                if set(query) == {"entryId"}:
                    self._json(200, {"history": history(entries, query["entryId"])})
                    return
                if not {"game"} <= set(query) <= {"game", "q"}:
                    raise ValueError("Expected game and optional query")
                self._json(200, {"entries": search(entries, query["game"], query.get("q", ""))})
                return
            if path == "/api/creation/publish" or path.startswith("/api/creation/publish/"):
                from gamingcreator.infrastructure.sandbox_publisher import SandboxPublisher

                publisher = SandboxPublisher(self.repository)
                try:
                    if path == "/api/creation/publish":
                        if set(query) != {"packageJobId"}:
                            raise ValueError("Expected package job ID")
                        self._json(200, {"records": publisher.history(query["packageJobId"])})
                    else:
                        if query or not re.fullmatch(r"/api/creation/publish/[0-9a-f]{32}", path):
                            raise ValueError("Unexpected publish status query")
                        self._json(200, publisher.status(path.rsplit("/", 1)[1]))
                except (OSError, ValueError) as error:
                    raise AppError(
                        "publish.status",
                        "无法核对这条本机模拟发布记录。原记录未改动。",
                        ExitCode.INPUT,
                    ) from error
                return
            if path == "/api/enterprise/team":
                if set(query) != {"projectId"}:
                    raise ValueError("Expected registered project ID")
                team = self.creation_jobs.team(query["projectId"])
                self._json(200, self.creation_jobs.team_snapshot(team))
                return
            if path in TEMPLATE_ROUTES:
                if set(query) != {"projectId"}:
                    raise ValueError("Expected registered project ID")
                self._json(
                    200, get_template(self.creation_jobs, query["projectId"], TEMPLATE_ROUTES[path])
                )
                return
            if path == "/api/enterprise/review":
                if set(query) == {"projectId", "packageJobId"}:
                    self._json(
                        200,
                        self.creation_jobs.package_review_context(
                            query["projectId"], query["packageJobId"]
                        ),
                    )
                    return
                if set(query) != {"packageJobId"}:
                    raise ValueError("Expected package job ID")
                context = self.creation_jobs.package_review_context(None, query["packageJobId"])
                self._json(200, {k: context[k] for k in ("review", "reviewToken")})
                return
            if path == "/api/enterprise/audit":
                if set(query) != {"projectId", "format"}:
                    raise ValueError("Expected project ID and format")
                audit_text, audit_name, audit_mime = self.creation_jobs.export_audit(
                    query["projectId"], query["format"]
                )
                audit_bytes = audit_text.encode("utf-8")
                self._headers(200, len(audit_bytes), audit_mime)
                self.send_header("Content-Disposition", f'attachment; filename="{audit_name}"')
                self.end_headers()
                if self.command != "HEAD":
                    self.wfile.write(audit_bytes)
                return
            if path == "/api/entitlement":
                if set(query) - {"projectId"}:
                    raise ValueError("Unexpected entitlement query")
                self._json(200, self.creation_jobs.entitlement_summary(query.get("projectId")))
                return
            if path == "/api/creation/feedback":
                if set(query) != {"projectId"}:
                    raise ValueError("Expected registered project ID")
                self._json(200, self.creation_jobs.feedback(query["projectId"]))
                return
            if path == "/api/creation/publication-feedback":
                from gamingcreator.ui import publication_feedback

                self._json(200, publication_feedback.history(self.creation_jobs, query))
                return
            if path == "/api/creation/publication-feedback/compare":
                from gamingcreator.ui import publication_feedback

                self._json(200, publication_feedback.compare(self.creation_jobs, query))
                return
            if path == "/api/creation/ad-batch-revisions":
                if set(query) != {"projectId", "planJobId", "expectedPlanReceiptSha256"}:
                    raise ValueError("Expected project, ad plan and receipt")
                self._json(
                    200,
                    self.creation_jobs.ad_batches.revisions(
                        query["projectId"], query["planJobId"], query["expectedPlanReceiptSha256"]
                    ),
                )
                return
            if (batch_route := _batch_route(path)) is not None:
                name, batch_id = batch_route
                service = getattr(self.creation_jobs, name)
                if batch_id is None:
                    if set(query) != {"projectId", service.scope_key}:
                        raise ValueError("Expected project and source job IDs")
                    self._json(200, service.catalog(query["projectId"], query[service.scope_key]))
                else:
                    if set(query) != {"projectId"}:
                        raise ValueError("Expected project identity")
                    self._json(200, service.get(batch_id, query["projectId"]))
                return
            if path == "/api/creation/jobs":
                if set(query) not in ({"projectId"}, {"projectId", "workId"}):
                    raise ValueError("Expected registered project ID")
                self._json(200, self.creation_jobs.catalog(query["projectId"], query.get("workId")))
                return
            if path.startswith("/api/creation/jobs/"):
                tail = path.removeprefix("/api/creation/jobs/")
                if tail.endswith("/packages"):
                    if set(query) != {"projectId"}:
                        raise ValueError("Expected registered project ID")
                    self._json(
                        200,
                        self.creation_jobs.packages(
                            tail.removesuffix("/packages"), query["projectId"]
                        ),
                    )
                    return
                if "/narration-files/" in tail:
                    job_id, name = tail.split("/narration-files/", 1)
                    if query not in ({}, {"download": "1"}):
                        raise ValueError("Invalid narration file query")
                    self._serve_media(
                        self.creation_jobs.narration_file(job_id, name),
                        query.get("download") == "1" or name == "narration.txt",
                        name,
                    )
                    return
                if tail.endswith("/shot-evidence"):
                    from gamingcreator.ui.narration_jobs import shot_evidence

                    if set(query) != {"project", "receipt"}:
                        raise ValueError("Expected project and narration receipt")
                    self._json(200, {"records": shot_evidence(
                        self.creation_jobs, tail.removesuffix("/shot-evidence"),
                        query["project"], query["receipt"],
                    )})
                    return
                if tail.endswith("/narration-timing"):
                    if set(query) != {"project", "receipt"}:
                        raise ValueError("Expected project and narration receipt")
                    self._json(
                        200,
                        self.creation_jobs.narration_timing(
                            tail.removesuffix("/narration-timing"),
                            query["project"],
                            query["receipt"],
                        ),
                    )
                    return
                if tail.endswith("/narration-text"):
                    if query:
                        raise ValueError("Unexpected narration text query")
                    self._serve_media(
                        self.creation_jobs.narration_text(tail.removesuffix("/narration-text")),
                        True,
                        "narration.txt",
                    )
                    return
                if "/package-files/" in tail:
                    job_id, name = tail.split("/package-files/", 1)
                    if query not in ({}, {"download": "1"}):
                        raise ValueError("Invalid package query")
                    resource = self.creation_jobs.package_file(job_id, name)
                    self._serve_media(
                        resource,
                        query.get("download") == "1" or name not in ("video.mp4", "cover.png"),
                        resource.download_name
                        if isinstance(resource, package_jobs.PackageResource)
                        else name,
                    )
                elif tail.endswith("/package"):
                    if query:
                        raise ValueError("Unexpected package query")
                    self._json(200, self.creation_jobs.package(tail.removesuffix("/package")))
                elif "/publication-files/" in tail:
                    job_id, name = tail.split("/publication-files/", 1)
                    if query not in ({}, {"download": "1"}):
                        raise ValueError("Invalid publication query")
                    self._serve_media(
                        self.creation_jobs.publication_file(job_id, name),
                        name != "cover.png" or query.get("download") == "1",
                        name,
                    )
                elif tail.endswith("/chapter-cards"):
                    from gamingcreator.ui.chapter_cards import chapter_cards

                    self._json(
                        200,
                        chapter_cards(
                            self.creation_jobs, tail.removesuffix("/chapter-cards"), query
                        ),
                    )
                elif tail.endswith("/publication"):
                    if query:
                        raise ValueError("Unexpected publication query")
                    self._json(
                        200, self.creation_jobs.publication(tail.removesuffix("/publication"))
                    )
                elif tail.endswith("/source-extension"):
                    from gamingcreator.ui.source_extension_jobs import quote

                    if set(query) != {"planId", "runId", "eventId", "clipId"}:
                        raise ValueError("Expected exact plan and search event identity")
                    self._json(
                        200,
                        quote(
                            self.creation_jobs,
                            tail.removesuffix("/source-extension"),
                            query["planId"],
                            query["runId"],
                            query["eventId"],
                            query["clipId"],
                        ),
                    )
                elif tail.endswith("/candidates"):
                    from gamingcreator.ui.replacement_jobs import candidates

                    if set(query) != {"planId"}:
                        raise ValueError("Expected selected plan ID")
                    self._json(
                        200,
                        candidates(
                            self.creation_jobs, tail.removesuffix("/candidates"), query["planId"]
                        ),
                    )
                elif tail.endswith("/candidate-video"):
                    from gamingcreator.ui.replacement_jobs import candidate_video

                    if set(query) != {"planId", "candidateManifestSha256", "candidateId"}:
                        raise ValueError("Expected exact candidate identity")
                    self._serve_media(
                        candidate_video(
                            self.creation_jobs,
                            tail.removesuffix("/candidate-video"),
                            query["planId"],
                            query["candidateManifestSha256"],
                            query["candidateId"],
                        ),
                        False,
                    )
                elif tail.endswith("/edit"):
                    if set(query) != {"planId"}:
                        raise ValueError("Expected selected plan ID")
                    self._json(
                        200, self.creation_jobs.edit(tail.removesuffix("/edit"), query["planId"])
                    )
                elif tail.endswith("/timeline"):
                    if (
                        not {"planId", "format"}
                        <= set(query)
                        <= {"planId", "format", "size", "music"}
                    ):
                        raise ValueError("Expected plan ID and timeline format")
                    if "music" in query and (
                        query["music"] != "include" or query["format"] == "srt"
                    ):
                        raise ValueError("Expected music=include for a timeline format")
                    self._require("timelineExport")
                    body, filename, content_type = self.creation_jobs.timeline_export(
                        tail.removesuffix("/timeline"),
                        query["planId"],
                        query["format"],
                        query.get("size", "1920x1080"),
                        include_music="music" in query,
                    )
                    self._headers(200, len(body), content_type + "; charset=utf-8")
                    self.send_header("Content-Disposition", f'attachment; filename="{filename}"')
                    self.end_headers()
                    self.wfile.write(body)
                elif tail.endswith("/narration-script"):
                    if set(query) != {"planId"}:
                        raise ValueError("Expected selected plan ID")
                    self._json(
                        200,
                        self.creation_jobs.narration_script(
                            tail.removesuffix("/narration-script"), query["planId"]
                        ),
                    )
                elif tail.endswith("/subtitles"):
                    if query:
                        raise ValueError("Unexpected subtitle query")
                    self._serve_media(
                        self.creation_jobs.subtitles(tail.removesuffix("/subtitles")),
                        True,
                        "subtitles.srt",
                    )
                elif tail.endswith("/video"):
                    if query not in ({}, {"download": "1"}):
                        raise ValueError("Invalid media query")
                    self._serve_media(
                        self.creation_jobs.video(tail.removesuffix("/video")),
                        query.get("download") == "1",
                    )
                else:
                    if query:
                        raise ValueError("Unexpected job query")
                    self._json(200, self.creation_jobs.get(tail))
                return
            if path == "/api/benchmark-workflows":
                if query:
                    raise ValueError("Unexpected workflow catalog fields.")
                self._json(200, self.benchmark_workflows.catalog())
                return
            if path == "/api/benchmark-workflow":
                if set(query) != {"workflow"}:
                    raise ValueError("Expected workflow identity.")
                self._json(200, self.benchmark_workflows.get(query["workflow"]))
                return
            if path == "/api/benchmark-bind-options":
                if set(query) != {"workflow", "project", "partition"}:
                    raise ValueError("Expected exact binding selection identity.")
                self._json(
                    200,
                    asyncio.run(
                        self.benchmark_workflows.binding_options(
                            query["workflow"], query["project"], query["partition"]
                        )
                    ),
                )
                return
            if path == "/api/benchmark-source":
                if set(query) != {"workflow", "attempt", "source"}:
                    raise ValueError("Expected registered source identity.")
                self._serve_media(
                    self.benchmark_workflows.media(
                        query["workflow"], query["attempt"], query["source"]
                    )
                )
                return
            if path == "/api/benchmark-file":
                if set(query) != {"workflow", "attempt", "file"}:
                    raise ValueError("Expected registered workflow file.")
                identifier, attempt, name = query["workflow"], query["attempt"], query["file"]
                if name.endswith(".html"):
                    data = self.benchmark_workflows.page(identifier, attempt, name)
                    # Renderer supplies a hash-only inline policy. Apply the same policy in the response.
                    policy = html.unescape(
                        data.decode()
                        .split('http-equiv="Content-Security-Policy" content="', 1)[1]
                        .split('"', 1)[0]
                    )
                    self._headers(
                        200,
                        len(data),
                        "text/html; charset=utf-8",
                        policy + "; frame-ancestors 'none'",
                    )
                    self.end_headers()
                    if self.command != "HEAD":
                        self.wfile.write(data)
                else:
                    self._send(
                        200,
                        self.benchmark_workflows.file(identifier, attempt, name),
                        "application/json; charset=utf-8",
                    )
                return
            if path == "/api/media-preparation":
                if set(query) != {"project", "job"}:
                    raise ValueError("Expected preparation identity.")
                self._json(200, self.preparation_jobs.get(query["project"], query["job"]))
                return
            if path == "/api/media-batches":
                if set(query) - {"project", "limit", "offset"} or "project" not in query:
                    raise ValueError("Expected batch catalog fields.")
                catalog = self.preparation_jobs.catalog(
                    query["project"],
                    limit=int(query.get("limit", "20")),
                    offset=int(query.get("offset", "0")),
                )
                project = preparation_project(self.repository, query["project"])
                self._json(200, attach_material_visibility(project, catalog))
                return
            if path not in {
                "/api/runs",
                "/api/tasks",
                "/api/acceptance-readiness",
                "/api/coverage-gap-report",
                "/api/shot-boundaries",
                "/api/frame-text",
                "/api/script-text-clues",
                "/api/inspect",
                "/api/media",
                "/api/evidence",
                "/api/detail-cost-history",
                "/api/waveform",
            }:
                self._json(404, {"code": "input.route", "message": "没有这个页面。"})
                return
            project = resolve_project(self.repository, query.get("project", ""))
            if path == "/api/runs":
                active_import = self.preparation_jobs.active(project, query["project"])
                runs = attach_material_visibility(
                    project, asyncio.run(project_runs_payload(project))
                )
                if self.analysis_jobs.is_active(project):
                    runs["activeAnalysis"] = True
                if active_import is not None:
                    runs["activePreparation"] = active_import
                self._json(
                    200,
                    attach_run_previews(runs, self.repository, query.get("project")),
                )
            elif path == "/api/tasks":
                handoff = query.get("handoff")
                if handoff is not None and (handoff != "1" or not query.get("run")):
                    raise ValueError("A handoff requires one exact run ID.")
                self._json(
                    200,
                    asyncio.run(
                        project_tasks_payload(
                            project,
                            limit=int(query.get("limit", "100")),
                            offset=int(query.get("offset", "0")),
                            run_id=query.get("run"),
                            project_reference=query.get("project"),
                            include_next_command=handoff == "1",
                        )
                    ),
                )
            elif path == "/api/acceptance-readiness":
                self._json(
                    200,
                    asyncio.run(
                        project_acceptance_readiness_payload(
                            project,
                            limit=int(query["limit"]) if "limit" in query else None,
                            offset=int(query.get("offset", "0")),
                            project_reference=query.get("project"),
                        )
                    ),
                )
            elif path == "/api/coverage-gap-report":
                self._json(
                    200,
                    asyncio.run(
                        project_coverage_gap_report_payload(
                            project,
                            limit=int(query.get("limit", "100")),
                            offset=int(query.get("offset", "0")),
                            coverage=query.get("coverage") or None,
                            project_reference=query.get("project"),
                        )
                    ),
                )
            elif path == "/api/shot-boundaries":
                self._json(
                    200,
                    asyncio.run(
                        cached_shots_payload(
                            project,
                            query.get("run", ""),
                            self.repository,
                            FfmpegShotDetector(self.repository),
                            project_reference=query.get("project", ""),
                        )
                    ),
                )
            elif path == "/api/script-text-clues":
                if set(query) != {"project", "runs", "narration", "receipt"}:
                    raise ValueError("Expected recordings and locked narration.")
                self._json(
                    200,
                    asyncio.run(
                        script_text.clues(
                            self.creation_jobs,
                            query["project"],
                            query["runs"].split(","),
                            query["narration"],
                            query["receipt"],
                        )
                    ),
                )
            elif path == "/api/frame-text":
                self._json(
                    200,
                    asyncio.run(
                        cached_frame_text_payload(
                            project,
                            query.get("run", ""),
                            self.repository,
                            WindowsOcrEngine(self.repository / ".cache" / "ocr-frames"),
                            project_reference=query.get("project", ""),
                            prepared=query.get("prepared") == "1",
                        )
                    ),
                )
            elif path == "/api/detail-cost-history":
                self._json(200, asyncio.run(detail_costs(project, query.get("run", ""))))
            elif path == "/api/waveform":
                self._json(200, self._waveform(project, query))
            elif path in {"/api/media", "/api/evidence"}:
                evidence_id = query.get("id", "") if path == "/api/evidence" else None
                self._media(
                    project,
                    query.get("run", ""),
                    evidence_id,
                    proxy=path == "/api/media" and query.get("proxy") == "1",
                )
            else:
                modes: dict[str, RetrievalMode] = {
                    "lexical": "lexical",
                    "semantic": "semantic",
                    "hybrid": "hybrid",
                }
                mode, top = query.get("mode", "hybrid"), int(query.get("top", "10"))
                if mode not in modes or not 1 <= top <= 100:
                    raise AppError(
                        "retrieval.configuration", "检索模式或条数无效。", ExitCode.INPUT
                    )
                inspection_payload = asyncio.run(
                    inspect_run(
                        project,
                        query.get("run", ""),
                        query.get("query", ""),
                        self.repository,
                        mode=modes[mode],
                        top_k=top,
                        project_reference=query.get("project"),
                        detail_profile=query.get("detailProfile", "v1"),
                        **({"partial": True} if query.get("partial") == "1" else {}),
                    )
                )
                self._json(200, inspection_payload)
        except AppError as error:
            self._json(
                error_status(error),
                {
                    "code": error.code,
                    "runId": error.run_id,
                    "message": error.message,
                    "exitCode": int(error.exit_code),
                },
            )
        except ConnectionError:
            return
        except (OSError, ValueError):
            self._json(
                400,
                {
                    "code": "input.request",
                    "message": "读取失败，请检查项目、运行和本地文件。",
                    "exitCode": 2,
                },
            )


# Chromium's restricted ports at or above 1024 (net/base/port_util.cc kRestrictedPorts).
CHROMIUM_UNSAFE_PORTS = frozenset(
    {1719, 1720, 1723, 2049, 3659, 4045, 4190, 5060, 5061, 6000, 6566}
    | set(range(6665, 6670))
    | {6679, 6697, 10080}
)


def create_server(host: str, port: int, repository: Path) -> ThreadingHTTPServer:
    if host != "127.0.0.1":
        raise ValueError("The inspection workspace only binds to 127.0.0.1")
    creations = CreationJobs(repository)
    reasoning = CreationReasoningService(creations, price_snapshot=DEEPSEEK_FLASH_20261004)
    jobs = MediaPreparationJobs(repository)
    analyses = AnalysisJobs(repository)
    words = AsrWordsJobs(repository)
    workflows = BenchmarkWorkflows(repository)
    handler = type(
        "WorkspaceHandler",
        (InspectionHandler,),
        {
            "repository": repository.resolve(),
            "runtime_identity": runtime_identity(Path(__file__).resolve().parents[1]),
            # An already-running backend must keep serving its own frontend after a source update.
            "static_assets": {
                route: ((STATIC / name).read_bytes(), mime)
                for route, (name, mime) in ASSETS.items()
            },
            "knowledge_web": KnowledgeWeb(KnowledgeStore(repository)),
            "media_cache": VerifiedMediaCache(),
            "creation_jobs": creations,
            "creation_reasoning": reasoning,
            "preparation_jobs": jobs,
            "analysis_jobs": analyses,
            "asr_words_jobs": words,
            "benchmark_workflows": workflows,
            "source_inventory_lock": Lock(),
        },
    )
    server = WorkspaceServer((host, port), handler)
    # Machines with a lowered dynamic port range (e.g. 1024+) can hand out a port that
    # Chromium/WebView2 refuses to open (ERR_UNSAFE_PORT); pick again in that case.
    for _ in range(32):
        if port != 0 or server.server_port not in CHROMIUM_UNSAFE_PORTS:
            break
        server.server_close()
        server = WorkspaceServer((host, port), handler)
    server.creation_jobs = creations
    server.creation_reasoning = reasoning
    server.preparation_jobs = jobs
    server.analysis_jobs = analyses
    server.asr_words_jobs = words
    server.benchmark_workflows = workflows
    return server


def serve(host: str, port: int, repository: Path) -> None:
    server = create_server(host, port, repository)
    print(f"Inspection UI: http://{host}:{server.server_port}/", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="打开本地素材检查工作台")
    parser.add_argument("--host", choices=("127.0.0.1",), default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--repository", type=Path, default=Path.cwd())
    args = parser.parse_args(list(argv) if argv is not None else None)
    serve(args.host, args.port, args.repository)
    return 0
