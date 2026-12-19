"""Persistent local creation jobs; OS ownership, not saved status, proves liveness."""

import asyncio
import hashlib
import json
import re
import shutil
import threading
import time
import unicodedata
from collections.abc import Iterator
from contextlib import contextmanager, suppress
from datetime import UTC, datetime
from fractions import Fraction
from pathlib import Path
from typing import Any
from uuid import uuid4

from gamingcreator.application.activity_rules import validate_campaign_rules
from gamingcreator.application.creation_feedback import (
    CreatorStructureChoice,
    normalize_edit_kinds,
    plan_preferences,
    summarize_feedback,
)
from gamingcreator.application.creative_planner import (
    AD_STUDIO_TEMPLATES,
    AD_VARIANT_PLANS,
    AD_VARIANTS_TEMPLATE,
    STUDIO_TEMPLATES,
)
from gamingcreator.application.douyin_contract import single_policy
from gamingcreator.application.edit_decision import select_edit_decision
from gamingcreator.application.manual_selection import (
    MANUAL_FPS,
    build_manual_report,
    normalize_manual_clips,
)
from gamingcreator.application.narration import NarrationRequest
from gamingcreator.application.narration_script import build_narration_script
from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.creation import CreativeBrief
from gamingcreator.domain.creation_audio import AudioMix
from gamingcreator.domain.creation_presentation import SUBTITLE_FIELDS
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.domain.platform_profile import validate_profile
from gamingcreator.domain.publication import validate_cover_title
from gamingcreator.infrastructure.creation_files import read_creation, write_creation
from gamingcreator.infrastructure.creation_planning import execute_plan_creation
from gamingcreator.infrastructure.creation_render import execute_render_creation
from gamingcreator.infrastructure.ffmpeg_media import hash_file
from gamingcreator.infrastructure.ffmpeg_render import FfmpegCreationRenderer
from gamingcreator.infrastructure.file_sharing import retry_file_sharing
from gamingcreator.infrastructure.local_files import read_bounded
from gamingcreator.infrastructure.local_paths import is_link, resolve_existing
from gamingcreator.infrastructure.local_reports import require_unchanged_source
from gamingcreator.infrastructure.music_library import MusicLibrary
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.writer_lock import ProjectWriterLock
from gamingcreator.ui import (
    narration_jobs,
    package_jobs,
    package_reviews,
    publication_jobs,
    script_origin,
    script_text,
)
from gamingcreator.ui.creation_work_catalog import jobs_in_work, recovery_targets
from gamingcreator.ui.media import MediaResource, VerifiedMediaCache
from gamingcreator.ui.revision_jobs import (
    MAX_REVISION_ANCESTORS,
    check_version_protection,
    editor,
    load_chain,
    missing_ad_voice_evidence,
    prepare_revision,
    render_revision,
    resolve_audio,
    resolve_overrides,
    revision_receipt_schema,
    save_revision,
)
from gamingcreator.ui.revision_jobs import (
    editable_clips as version_clips,
)
from gamingcreator.ui.studio_local_picker import registered_creation_project


def fail(code: str, message: str, conflict: bool = False) -> AppError:
    return AppError(code, message, ExitCode.STORAGE if conflict else ExitCode.INPUT)


class RevisionConflict(AppError):
    def __init__(self, comparison: dict[str, Any]) -> None:
        super().__init__(
            "creation.revision_conflict",
            "同一方案已有新版本。当前修改仍保留，请核对后决定是否另存。",
            ExitCode.STORAGE,
        )
        self.comparison = comparison


def _verified_feedback_projection(
    report: dict[str, Any], request: dict[str, Any]
) -> dict[str, Any]:
    selection = request["creatorFeedback"]
    applied = [
        index for index, plan in enumerate(report["plans"]) if plan.get("rankedByCreatorFeedback")
    ]
    evidence = report.get("ordering", {}).get("creatorFeedback")
    if evidence != {**selection, "applied": bool(applied)} or (
        applied
        and (
            applied != [0]
            or report["plans"][0]["id"] != selection["sourcePlanId"]
            or not report["plans"][0]["ready"]
        )
    ):
        raise ValueError("Plan feedback differs from the verified request")
    return dict(evidence)


def expected_presentation_receipt(request: dict[str, Any], burned: bool) -> dict[str, Any] | None:
    """The presentation receipt a render of this request must carry (TD027).

    Mirrors the renderer: a subtitle style counts only when subtitles were actually burned.
    """
    from gamingcreator.domain.creation_presentation import PresentationOptions

    options = PresentationOptions.from_request(request) or PresentationOptions()
    if not burned:
        options = options.without_subtitle_look()
    return options.receipt()


NAME_FILE = "name.json"
NAME_SCHEMA = "job-name-v1"
NAME_MAX = 60


def identity(value: object) -> str:
    if not isinstance(value, str) or re.fullmatch("[0-9a-f]{32}", value) is None:
        raise fail("creation.input", "无效任务标识。")
    return value


class CreationJobs:
    def __init__(self, repository: Path) -> None:
        self.repository = repository.resolve()
        self.root = self.repository / ".cache/workspace/creations"
        if resolve_existing(self.root) != self.root or any(
            is_link(parent)
            for parent in (self.root, *self.root.parents)
            if parent.is_relative_to(self.repository)
        ):
            raise fail("creation.artifact_invalid", "任务根目录不能使用链接。", True)
        self.root.mkdir(parents=True, exist_ok=True)
        self.jobs = self.root / "jobs"
        self.safe(self.jobs)
        self.jobs.mkdir(exist_ok=True)
        self.threads: list[threading.Thread] = []
        self.narration_contexts: dict[
            str, tuple[CancellationContext, asyncio.AbstractEventLoop | None]
        ] = {}
        self.narration_cancel_requests: set[str] = set()
        self.narration_lock = threading.Lock()
        self._render_lock = threading.Lock()
        self._render_progress: dict[str, dict[str, str | int]] = {}
        self.cache = VerifiedMediaCache()
        from gamingcreator.ui.ad_batches import AdBatches
        from gamingcreator.ui.package_batches import PackageBatches

        self.package_batches = PackageBatches(self)
        self.ad_batches = AdBatches(self)

    def safe(self, path: Path) -> Path:
        resolved = resolve_existing(path)
        if not resolved.is_relative_to(self.root) or any(
            is_link(parent) for parent in (path, *path.parents) if parent.is_relative_to(self.root)
        ):
            raise fail("creation.artifact_invalid", "任务文件位置无效。", True)
        return resolved

    def read(self, path: Path) -> dict[str, Any]:
        path = self.safe(path)
        if path.stat().st_size > 32_000_000:
            raise ValueError("Oversize job document")
        value = json.loads(
            retry_file_sharing(lambda: path.read_text(encoding="utf-8"), reading=True)
        )
        if not isinstance(value, dict):
            raise ValueError("Invalid job document")
        return value

    def save(self, path: Path, value: dict[str, Any]) -> None:
        self.safe(path)
        temporary = path.with_name(path.name + "." + uuid4().hex + ".tmp")
        with temporary.open("x", encoding="utf-8") as handle:
            json.dump(value, handle, ensure_ascii=False)
        retry_file_sharing(lambda: temporary.replace(path))

    def directory(self, job_id: str) -> Path:
        directory = self.safe(self.jobs / identity(job_id))
        if not directory.is_dir():
            raise fail("creation.not_found", "找不到任务。")
        return directory

    def project(self, project_id: object) -> Path:
        try:
            if not isinstance(project_id, str):
                raise ValueError("Invalid project identity.")
            project = registered_creation_project(self.repository, project_id)
        except (AppError, OSError, ValueError):
            raise fail("creation.not_found", "找不到登记项目。") from None
        if self.root.is_relative_to(project):
            raise fail("creation.input", "任务输出不能位于输入项目内。")
        return project

    def submit_manual_plan(self, value: object) -> dict[str, object]:
        if not isinstance(value, dict) or set(value) - {"workId", "scriptOrigin"} != {
            "requestId",
            "projectId",
            "clips",
            "game",
        }:
            raise ValueError("请提供项目名称和选段。")
        game = value["game"]
        if not isinstance(game, str) or not 1 <= len(game.strip()) <= 100:
            raise ValueError("项目名称须为 1 至 100 个字符。")
        clips = normalize_manual_clips(value["clips"])
        duration = sum(clip["endUs"] - clip["startUs"] for clip in clips)
        seconds = (duration + 999_999) // 1_000_000
        origin = {}
        if "scriptOrigin" in value:
            record = script_origin.describe(self, value["projectId"], clips, value["scriptOrigin"])
            if "screenText" in record:
                asyncio.run(script_text.recheck(self, value["projectId"], record))
            seconds = record["outputFrames"] // MANUAL_FPS
            origin = {"scriptOrigin": value["scriptOrigin"]}
        return self.submit(
            "plan",
            {
                "requestId": value["requestId"],
                "projectId": value["projectId"],
                "manualClips": clips,
                **origin,
                **({"workId": value["workId"]} if "workId" in value else {}),
                "runIds": list(dict.fromkeys(clip["runId"] for clip in clips)),
                "fps": MANUAL_FPS,
                "brief": {
                    "game": game.strip(),
                    "contentType": "feature_showcase",
                    "platforms": ["bilibili"],
                    "targetDuration": seconds,
                    "objective": script_origin.TITLE if origin else "按手动选段顺序剪辑",
                    "audience": "玩家",
                    "tone": "自然",
                    "mandatoryTopics": [],
                    "exclude": [],
                },
            },
            manual=True,
        )

    def submit(
        self, kind: str, request: dict[str, Any], *, manual: bool = False, interactive: bool = False
    ) -> dict[str, object]:
        if kind not in (
            "plan",
            "revision",
            "render",
            "publication",
            "package",
            "narration",
        ) or not isinstance(request, dict):
            raise fail("creation.input", "无效任务类型。")
        expected = {"requestId", "projectId", "runIds", "brief", "fps"}
        if manual:
            if kind != "plan":
                raise ValueError("手动选段只能创建剪辑方案。")
            expected |= {"manualClips"} | ({"scriptOrigin"} & request.keys())
        if kind == "narration":
            expected = {"requestId", "projectId", "text", "voiceId"}
        if kind == "revision":
            expected = {
                "requestId",
                "parentJobId",
                "planId",
                "expectedParentReceiptSha256",
                "clips",
            }
        elif kind == "render":
            expected = (
                {"requestId", "revisionJobId", "width", "height"}
                if "revisionJobId" in request
                else {"requestId", "planJobId", "planId", "width", "height"}
            )
        if kind == "publication":
            expected = {
                "requestId",
                "renderJobId",
                "expectedRenderReceiptSha256",
                "coverFrame",
                "title",
                "description",
                "tags",
            }
        if kind == "package":
            expected = {
                "requestId",
                "publicationJobId",
                "expectedPublicationReceiptSha256",
                "profile",
            }
        optional = (
            {
                "subtitleMode",
                "safeAreaMarginPercent",
                "badgeText",
                "badgeCorner",
                *SUBTITLE_FIELDS,
                "wordHighlights",
                "asrWords",
                "asrWordBindings",
                "expectedParentReceiptSha256",
                "adCaptionFallback",
            }
            if kind == "render"
            else (
                {
                    "subtitleOverrides",
                    "audioMix",
                    "candidateManifestSha256",
                    "sourceExtensionRunId",
                    "revisionGuard",
                    "versionProtection",
                    "replacements",
                    "insertions",
                    "narration",
                    "overlays",
                }
                if kind == "revision"
                else {"costConfirmationYuan", "segment", "maxSeconds"}
                if kind == "narration"
                else {"coverTitle"}
                if kind == "publication"
                else {
                    "eventIds",
                    "clipRanges",
                    "reasoningPreparedHash",
                    "workId",
                    "localCompletion",
                    "creatorFeedback",
                    "campaignRules",
                    "campaignNotes",
                    "template",
                }
                if kind == "plan"
                else set()
            )
        )
        if set(request) - optional != expected:
            raise fail("creation.input", "请填写完整创作参数。")
        if kind == "render" and request.get("subtitleMode", "none") not in (
            "none",
            "sidecar",
            "burn",
        ):
            raise fail("creation.input", "无效字幕选项。")
        if (
            kind == "render"
            and any(field in request for field in SUBTITLE_FIELDS)
            and request.get("subtitleMode") != "burn"
        ):
            raise fail("creation.input", "字幕样式只用于烧入字幕。")
        if kind == "render":
            if "adCaptionFallback" in request and (
                request["adCaptionFallback"] is not True or request.get("subtitleMode") != "burn"
            ):
                raise fail("creation.input", "广告字幕补充需要烧入字幕。")
            try:
                from gamingcreator.infrastructure.asr_words import parse_word_highlight_bindings

                parse_word_highlight_bindings(request)
            except ValueError as error:
                raise fail("creation.input", "请填写已核对的词级结果。") from error
            try:
                from gamingcreator.domain.creation_presentation import PresentationOptions

                PresentationOptions.from_request(request)
            except ValueError as error:
                raise fail("creation.input", str(error)) from error
        if kind == "plan" and "campaignNotes" in request:
            note = request["campaignNotes"]
            if (
                manual
                or not isinstance(request["brief"], dict)
                or request["brief"].get("contentType") != "campaign"
                or not isinstance(note, str)
                or not note.strip()
                or len(note) > 1000
                or any(unicodedata.category(c) in {"Cc", "Cs"} and c not in "\n\r\t" for c in note)
            ):
                raise fail("creation.input", "活动备忘仅适用于活动投稿方案，请填写 1–1000 字。")
        if kind == "publication" and "coverTitle" in request:
            try:
                validate_cover_title(request["coverTitle"])
            except ValueError as error:
                raise fail("creation.input", str(error)) from error
        if kind == "package":
            try:
                validate_profile(request["profile"])
            except ValueError as error:
                raise fail("creation.input", str(error)) from error
        request_id = identity(request["requestId"])
        from gamingcreator.ui.creation_budget_scope import request_digest

        digest = request_digest(kind, request)
        root_lock = ProjectWriterLock(self.root)
        for attempt in range(100):
            try:
                root_lock.acquire()
                break
            except AppError as error:
                if error.code != "storage.writer_busy" or attempt == 99:
                    raise
                time.sleep(0.01)
        try:
            registration = self.root / (request_id + ".json")
            if registration.exists():
                prior = self.read(registration)
                if prior["digest"] != digest:
                    raise fail("creation.conflict", "同一请求标识已有不同内容。", True)
                job = self.get(prior["jobId"])
                return {key: job[key] for key in ("jobId", "kind", "status")}
            # A repeated request above stays idempotent; only new work counts against a plan.
            self.check_entitlement(kind, request)
            parent_id = None
            parent_digest = None
            if kind == "narration":
                project = self.project(request["projectId"])
                NarrationRequest(
                    request_id, request["projectId"], request["text"], request["voiceId"]
                )
                try:
                    if "segment" in request:
                        from gamingcreator.ui.narration_segment_jobs import resolve

                        resolve(self, request)
                    reused = narration_jobs.paid_gate(self, request)
                except ValueError as error:
                    raise fail("creation.input", str(error)) from error
                if reused is not None:
                    return {"jobId": reused, "kind": "narration", "status": "completed"}
                project_id = request["projectId"]
            elif kind == "plan":
                project = self.project(request["projectId"])
                if manual:
                    from gamingcreator.infrastructure.studio_materials import (
                        removed_imports,
                        removed_sources,
                    )

                    hidden_runs = {run for _, run in removed_imports(project)}
                    hidden_sources = removed_sources(project)
                    if any(
                        clip["runId"] in hidden_runs or clip["sourceSha256"] in hidden_sources
                        for clip in request["manualClips"]
                    ):
                        raise fail("creation.input", "选段含已移除素材，请恢复素材或重新选片。")
                if "workId" in request:
                    from gamingcreator.infrastructure.creation_work_store import CreationWorkStore

                    CreationWorkStore(self.safe(self.root / "works")).read(
                        request["workId"], request["projectId"]
                    )
                brief = CreativeBrief.from_json(request["brief"])
                excluded = {item.strip().casefold() for item in brief.exclude}
                if any(item.strip().casefold() in excluded for item in brief.mandatory_topics):
                    raise fail("creation.input", "必讲内容和避开内容重复，请先修改需求。")
                if "template" in request:
                    if (
                        request["template"] not in STUDIO_TEMPLATES
                        or "reasoningPreparedHash" in request
                        or (
                            request["template"] in AD_STUDIO_TEMPLATES
                            and brief.content_type != "ad"
                        )
                    ):
                        raise ValueError("无效的剪辑方案结构。")
                if "campaignRules" in request:
                    if brief.content_type != "campaign":
                        raise ValueError("活动要求只能用于活动投稿方案。")
                    validate_campaign_rules(request["campaignRules"])
                runs = request["runIds"]
                if (
                    not isinstance(runs, list)
                    or not runs
                    or any(not isinstance(run, str) or not run for run in runs)
                    or len(runs) != len(set(runs))
                ):
                    raise fail("creation.input", "请选择不同的已完成素材。")
                if type(request["fps"]) is not int or not 1 <= request["fps"] <= 120:
                    raise fail("creation.input", "无效输出帧率。")
                # A clip basket: plans may use only these analysed events (ids carry their run).
                events = request.get("eventIds", [])
                if (
                    not isinstance(events, list)
                    or ("eventIds" in request and not events)
                    or len(events) > 500
                    or any(not isinstance(e, str) or not e for e in events)
                    or len(events) != len(set(events))
                    or any(e.split(":", 1)[0] not in runs for e in events)
                ):
                    raise fail("creation.input", "片段篮里的片段无效，或不属于所选录像。")
                if "clipRanges" in request:
                    from gamingcreator.application.creative_planner import validate_clip_ranges

                    try:
                        if not isinstance(request["clipRanges"], list):
                            raise ValueError("Clip ranges must be a list.")
                        validate_clip_ranges(request["clipRanges"], tuple(events))
                    except ValueError as error:
                        raise fail("creation.input", str(error)) from error
                if "reasoningPreparedHash" in request:
                    from gamingcreator.ui.plan_reasoning_jobs import (
                        verified_completion,
                        verified_plan,
                    )

                    verified_plan(
                        self, request
                    ) if "localCompletion" not in request else verified_completion(self, request)
                if "creatorFeedback" in request:
                    self._verify_creator_feedback(request)
                project_id = request["projectId"]
            elif kind == "package":
                parent_id = identity(request["publicationJobId"])
                project_id, parent_digest = package_jobs.prepare(self, request)
                project = self.project(project_id)
            elif kind == "publication":
                parent_id = identity(request["renderJobId"])
                try:
                    project_id, parent_digest = publication_jobs.prepare(self, request)
                except ValueError as error:
                    raise fail(
                        "creation.input", publication_jobs.user_input_message(error)
                    ) from error
                project = self.project(project_id)
            elif kind == "revision" or "revisionJobId" in request:
                parent_id = identity(
                    request["parentJobId"] if kind == "revision" else request["revisionJobId"]
                )
                chain = load_chain(self, parent_id, request.get("planId"))
                if kind == "revision":
                    if len(chain.ancestry) >= MAX_REVISION_ANCESTORS:
                        raise fail(
                            "creation.conflict",
                            "这条版本链已达保存上限，请从较早版本继续编辑。",
                            True,
                        )
                    if request["expectedParentReceiptSha256"] != chain.digest:
                        raise fail("creation.conflict", "父版本已更改，请重新打开编辑器。", True)
                    revised, _ = prepare_revision(self, request, chain)
                    check_version_protection(chain, request, revised)
                    if interactive or "revisionGuard" in request:
                        self._check_revision_guard(request, chain.project_id)
                    resolve_overrides(request, chain.subtitle_overrides, revised, chain.root_sha)
                    frames = (
                        revised["segments"][-1]["outputStartFrame"]
                        + revised["segments"][-1]["outputFrames"]
                    )
                    resolve_audio(self, request, chain.audio_mix, frames)
                    from gamingcreator.infrastructure.overlay_assets import OverlayAssetLibrary
                    from gamingcreator.ui.overlay_jobs import resolve_selection

                    resolve_selection(
                        OverlayAssetLibrary(self.repository), request, chain.overlays, frames
                    )
                    narration_jobs.resolve(
                        self,
                        request,
                        chain.narration,
                        chain.project_id,
                        frames,
                        chain.plan.fps,
                        placement_context=(chain.digest, chain.plan_id, chain.root_sha, revised),
                    )
                elif self.read(self.directory(parent_id) / "status.json")["kind"] != "revision":
                    raise fail("creation.conflict", "请选择已完成编辑版本。", True)
                elif missing_topics := missing_ad_voice_evidence(chain):
                    raise fail(
                        "creation.input",
                        "旁白仍提到已删改画面的卖点「"
                        + "、".join(missing_topics)
                        + "」。请在声音页更新旁白并保存，再导出。",
                    )
                project_id = chain.project_id
                project = self.project(project_id)
                parent_digest = chain.digest
            else:
                parent_id = identity(request["planJobId"])
                parent = self.get(parent_id)
                if parent["kind"] != "plan" or parent["status"] != "completed":
                    raise fail("creation.conflict", "父方案尚未完成。", True)
                report = self.plan_report(self.directory(parent_id))
                select_edit_decision(report, request["planId"])
                project_id = parent["projectId"]
                project = self.project(project_id)
                parent_digest = hash_file(self.directory(parent_id) / "result/receipt.json")
            if kind == "render":
                if (
                    "expectedParentReceiptSha256" in request
                    and request["expectedParentReceiptSha256"] != parent_digest
                ):
                    raise fail("creation.conflict", "待导出的剪辑回执已变化。", True)
                for key in ("width", "height"):
                    if (
                        type(request[key]) is not int
                        or not 16 <= request[key] <= 3840
                        or request[key] % 2
                    ):
                        raise fail("creation.input", "输出尺寸需为16至3840的偶数。")
            job_id = uuid4().hex
            directory = self.safe(self.jobs / job_id)
            directory.mkdir()
            owner = ProjectWriterLock(directory)
            owner.acquire()
            try:
                now = datetime.now(UTC).isoformat()
                state = {
                    "jobId": job_id,
                    "kind": kind,
                    "status": "pending",
                    "createdAt": now,
                    "updatedAt": now,
                    "projectId": project_id,
                    "parentJobId": parent_id,
                    "error": None,
                }
                if kind == "render":
                    from gamingcreator.application.entitlements import watermark_for

                    # Decided once at registration, so a later plan change never alters a job.
                    state["watermark"] = watermark_for(self.entitlement_selection())
                self.save(
                    directory / "request.json",
                    {"request": request, "digest": digest, "parentReceiptSha256": parent_digest},
                )
                if kind == "plan" and not manual:
                    (directory / "input").mkdir()
                    self.save(directory / "input/brief.json", request["brief"])
                    # Captured once, so re-running the job never depends on later history.
                    try:
                        summary = self.feedback(request["projectId"])
                        preferences = plan_preferences(summary)
                        edit_kinds = normalize_edit_kinds(summary.get("editKinds"))
                    except Exception:
                        preferences, edit_kinds = {}, {}  # Statistics never block planning.
                    self.save(directory / "input/preferences.json", preferences)
                    self.save(
                        directory / "input/edit-habits.json",
                        {"schemaVersion": "creation-edit-habits-v1", "editKinds": edit_kinds},
                    )
                self.save(directory / "status.json", state)
                self.save(registration, {"digest": digest, "jobId": job_id})
                if kind == "narration":
                    with self.narration_lock:
                        self.narration_contexts[job_id] = (CancellationContext(job_id, 3600), None)
                worker = threading.Thread(
                    target=self.execute,
                    args=(directory, state, request, project, owner),
                    daemon=True,
                )
                self.threads.append(worker)
                worker.start()
            except BaseException:
                with self.narration_lock:
                    self.narration_contexts.pop(job_id, None)
                    self.narration_cancel_requests.discard(job_id)
                owner.close()
                raise
            return {"jobId": job_id, "kind": kind, "status": "pending"}
        finally:
            root_lock.close()

    def _verify_creator_feedback(self, request: dict[str, Any]) -> None:
        try:
            if "reasoningPreparedHash" in request or "localCompletion" in request:
                raise ValueError("Derived jobs cannot consume structure feedback")
            choice = CreatorStructureChoice.from_json(request["creatorFeedback"])
            source = self.directory(choice.source_job_id)
            state = self.read(source / "status.json")
            stored = self.read(source / "request.json")["request"]
            if (
                state["kind"] != "plan"
                or state["status"] != "completed"
                or stored["projectId"] != request["projectId"]
                or stored.get("workId") != request.get("workId")
                or stored["brief"]["contentType"] != request["brief"]["contentType"]
            ):
                raise ValueError("Structure feedback belongs to another planning scope")
            verified = self.verify(source, state)
            if verified.get("feedbackReceiptSha256") != choice.source_receipt_sha256 or not any(
                plan["id"] == choice.source_plan_id and plan["ready"] for plan in verified["plans"]
            ):
                raise ValueError("Structure feedback requires a verified ready template")
            if choice.outcome is not None:
                from gamingcreator.ui.publication_feedback import verify_reference

                verify_reference(self, request, choice)
        except (AppError, OSError, ValueError, KeyError, TypeError) as error:
            raise fail("creation.input", "方案反馈来源已失效，请清除偏好后重新选择。") from error

    @staticmethod
    def _verify_manual_segments(report: dict[str, Any], request: dict[str, Any]) -> None:
        plans = report["plans"]
        if len(plans) != 1 or plans[0]["id"] != "manual":
            raise ValueError("Expected the saved manual plan")
        rows = plans[0]["segments"]
        for row, clip in zip(rows, request["manualClips"], strict=True):
            if (
                any(row[key] != clip[key] for key in ("runId", "sourceSha256", "startUs"))
                or not clip["startUs"] < row["endUs"] <= clip["endUs"]
            ):
                raise ValueError("Manual segment differs from the persisted selection")

    async def _save_manual_plan(
        self, directory: Path, project: Path, request: dict[str, Any]
    ) -> None:
        store = await SqliteTimelineStore.open(project, read_only=True)
        try:
            timelines = tuple(
                [
                    await store.load_timeline(run_id, require_completed=False)
                    for run_id in request["runIds"]
                ]
            )
        finally:
            await store.close()
        report = build_manual_report(request["manualClips"], timelines, request["brief"])
        context = CancellationContext(directory.name, 3600)
        checked = set()
        for timeline in timelines:
            asset = timeline.run.asset
            key = (asset.source_path, asset.sha256)
            if key not in checked:
                await require_unchanged_source(
                    asset, context, "原片位置或内容已变动，请重新添加素材。"
                )
                checked.add(key)
        if "screenText" in request.get("scriptOrigin", {}):
            await script_text.recheck(self, request["projectId"], request["scriptOrigin"])
        script_origin.bind(self, request, report, creating=True)
        write_creation(directory / "result", {"plans.json": report}, (project,))

    def plan_report(self, directory: Path) -> dict[str, Any]:
        receipt = self.read(directory / "result/receipt.json")
        if receipt.get("schemaVersion") != "creation-receipt-v1" or set(
            receipt.get("files", {})
        ) != {"plans.json"}:
            raise ValueError("Invalid plan receipt")
        path = self.safe(directory / "result/plans.json")
        raw = read_bounded(path, 32_000_000)
        if hashlib.sha256(raw).hexdigest() != receipt["files"]["plans.json"]:
            raise ValueError("Invalid plan hash")
        report = json.loads(raw)
        if not isinstance(report, dict):
            raise ValueError("Invalid plan document")
        return report

    def verify(
        self, directory: Path, state: dict[str, Any], *, read_only: bool = False
    ) -> dict[str, Any]:
        receipt_path = self.safe(directory / "result/receipt.json")
        digest = hash_file(receipt_path)
        if (state["status"] == "completed" and "resultReceiptSha256" not in state) or state.get(
            "resultReceiptSha256", digest
        ) != digest:
            raise ValueError("Receipt changed")
        stored = self.read(directory / "request.json")
        result_receipt = self.read(receipt_path)
        if (
            result_receipt.get("jobId") != directory.name
            or result_receipt.get("requestDigest") != stored["digest"]
        ):
            raise ValueError("Result belongs to another job")
        canonical = json.dumps(
            {"kind": state["kind"], "request": stored["request"]},
            sort_keys=True,
            ensure_ascii=False,
        )
        if (
            hashlib.sha256(canonical.encode()).hexdigest() != stored["digest"]
            or state["jobId"] != directory.name
        ):
            raise ValueError("Invalid persisted job identity")
        if state["kind"] == "narration":
            narration_jobs.verify_asset(self, directory, state, stored)
        elif state["kind"] == "plan":
            report = self.plan_report(directory)
            request = stored["request"]
            if ("manualClips" in request) != (report.get("sourceMode") == "manual"):
                raise ValueError("Result source mode differs from the persisted request")
            if "manualClips" in request:
                self._verify_manual_segments(report, request)
                script_origin.bind(self, request, report)
                state["sourceMode"] = "manual"
            if "localCompletion" in request:
                from gamingcreator.ui.plan_reasoning_jobs import verified_completion

                if report != verified_completion(self, request):
                    raise ValueError("Local completion differs from verified parent.")
            if request.get("template") == AD_VARIANTS_TEMPLATE:
                ids = [plan["id"] for plan in report["plans"] if plan["ready"]]
                if (
                    not ids
                    or len(ids) != len(report["plans"])
                    or not set(ids) <= set(AD_VARIANT_PLANS)
                    or len(ids) != len(set(ids))
                ):
                    raise ValueError("Result does not match the persisted ad variant request")
            elif "template" in request and len(report["plans"]) != 1:
                raise ValueError("Result does not match the persisted request")
            if (
                report.get("brief") != request["brief"]
                or report.get("fps") != request["fps"]
                or report.get("campaignRules") != request.get("campaignRules")
                or report.get("campaignNotes") != request.get("campaignNotes")
                or report.get("selectedTemplate") != request.get("template")
                or any(
                    segment.get("runId") not in request["runIds"]
                    for plan in report["plans"]
                    for segment in plan["segments"]
                )
            ):
                raise ValueError("Result does not match the persisted request")
            state.update({key: report[key] for key in ("plans", "brief", "fps")})
            if "template" in request:
                state["template"] = request["template"]
            state["sourceRunIds"] = request["runIds"]
            for key in ("campaignRules", "campaignNotes"):
                if key in request:
                    state[key] = report[key]
            if report.get("planner") == "offline-template-v1":
                state["feedbackReceiptSha256"] = digest
                if isinstance(report.get("scoring"), dict):
                    state["scoring"] = report["scoring"]
            if "creatorFeedback" in request:
                state["creatorFeedback"] = _verified_feedback_projection(report, request)
            if report.get("candidateCountReason"):
                state["candidateCountReason"] = report["candidateCountReason"]
            # Do not alter the immutable original report.
            state = json.loads(json.dumps(state))
            for plan in state["plans"]:
                for segment in plan["segments"]:
                    segment.pop("sourcePath", None)
        elif state["kind"] == "package":
            package_jobs.verify(self, directory, state, stored, result_receipt)
        elif state["kind"] == "publication":
            publication_jobs.verify_publication(self, directory, state, stored, result_receipt)
        elif state["kind"] == "revision":
            chain = load_chain(self, directory.name, pending=state["status"] != "completed")
            state["editor"] = editor(chain, directory.name)
        else:
            request = stored["request"]
            parent_id = request.get("revisionJobId", request.get("planJobId"))
            if state["parentJobId"] != parent_id:
                raise ValueError("Invalid parent job identity")
            parent = self.directory(parent_id)
            parent_state = self.read(parent / "status.json")
            parent_receipt = hash_file(self.safe(parent / "result/receipt.json"))
            if (
                parent_state.get("resultReceiptSha256") != parent_receipt
                or parent_receipt != stored["parentReceiptSha256"]
            ):
                raise ValueError("Parent receipt changed")
            audio_mix = AudioMix()
            narration = None
            expected_overlays = None
            if "revisionJobId" in request:
                chain = load_chain(self, parent_id, read_only=read_only)
                parent_report, expected_edl = chain.report, chain.edl
                audio_mix = chain.audio_mix
                narration = chain.narration
                expected_overlays = chain.overlays.to_json() if chain.overlays.items else None
                if state["projectId"] != chain.project_id:
                    raise ValueError("Render project changed")
            else:
                parent_report = self.plan_report(parent)
                expected_edl = select_edit_decision(parent_report, request["planId"])
            selected_edl, selection_report, _ = read_creation(self.safe(directory / "selection"))
            if selection_report != parent_report or selected_edl != expected_edl:
                raise ValueError("Selection belongs to another request")
            receipt = self.read(receipt_path)
            if receipt.get("overlays") != expected_overlays:
                raise ValueError("Render overlay selection changed")
            if (
                receipt.get("width") != request["width"]
                or receipt.get("height") != request["height"]
            ):
                raise ValueError("Render dimensions changed")
            if receipt.get("audioMix", AudioMix().to_json()) != audio_mix.to_json():
                raise ValueError("Render audio configuration changed")
            music = (
                None
                if audio_mix.bgm is None
                else MusicLibrary(self.repository).resolve(
                    audio_mix.bgm.track_id, audio_mix.bgm.track_receipt_sha256
                )
            )
            if receipt.get("music") != (None if music is None else music.public()):
                raise ValueError("Render music identity changed")
            cue = audio_mix.effect
            effect = (
                MusicLibrary(self.repository).resolve(cue.track_id, cue.track_receipt_sha256)
                if cue
                else None
            )
            if receipt.get("effect") != (effect.public() if effect else None):
                raise ValueError("Render effect identity changed")
            selection = self.safe(directory / "selection/receipt.json")
            if receipt.get("creationReceiptSha256") != hash_file(selection):
                raise ValueError("Render belongs to another selection")
            mode = request.get("subtitleMode", "none")
            if mode not in ("none", "sidecar", "burn"):
                raise ValueError("Invalid saved subtitle mode")
            subtitles = receipt.get("subtitles")
            burned_count = None
            if isinstance(subtitles, dict) and mode == "burn":
                burned_count = subtitles.get("burnedCueCount", subtitles.get("cueCount"))
                if type(burned_count) is not int or burned_count < 0:
                    raise ValueError("Invalid burned subtitle count")
            burned = burned_count is not None and burned_count > 0
            if receipt.get("presentation") != expected_presentation_receipt(request, burned):
                raise ValueError("Render presentation changed")
            expected_files = {"video.mp4"}
            if mode != "none":
                expected_files.add("subtitles.srt")
            # Earlier burns have no ASS companion. Never discover one from disk.
            if burned and "captions.ass" in receipt.get("files", {}):
                expected_files.add("captions.ass")
                ass = self.safe(directory / "result/captions.ass")
                if not ass.stat().st_size or hash_file(ass) != receipt["files"]["captions.ass"]:
                    raise ValueError("Burned subtitle file changed")
            if narration is not None:
                from gamingcreator.infrastructure.narration_mix import narration_receipt

                narration_asset = narration_jobs.asset(
                    self, narration, state["projectId"], read_only=read_only
                )
                if receipt.get("narration") != narration_receipt(
                    narration, narration_asset, receipt["fpsNumerator"]
                ):
                    raise ValueError("Render narration identity changed")
                expected_files.add("narration.txt")
                text = self.safe(directory / "result/narration.txt")
                if (
                    hash_file(text) != narration_asset.text_sha256
                    or receipt["files"].get("narration.txt") != narration_asset.text_sha256
                ):
                    raise ValueError("Render narration text changed")
            elif "narration" in receipt:
                raise ValueError("Render contains unselected narration")
            if subtitles is not None or mode != "none":
                if (
                    not isinstance(subtitles, dict)
                    or subtitles.get("mode") != mode
                    or type(subtitles.get("cueCount")) is not int
                    or subtitles["cueCount"] < 0
                    or (mode != "burn" and "burnedCueCount" in subtitles)
                ):
                    raise ValueError("Invalid subtitle receipt")
            if request.get("adCaptionFallback") is True and not burned:
                raise ValueError("Ad batch render must include captions")
            video = self.safe(directory / "result/video.mp4")
            if (
                receipt.get("schemaVersion") != "creation-render-receipt-v1"
                or receipt.get("status") != "completed"
                or set(receipt.get("files", {})) != expected_files
            ):
                raise ValueError("Invalid render receipt")
            resource = MediaResource(video, receipt["files"]["video.mp4"], "video/mp4")
            with self.cache.open(resource):
                size = video.stat().st_size
            base = "/api/creation/jobs/" + state["jobId"] + "/video"
            state["artifact"] = {
                "mediaType": "video/mp4",
                "sizeBytes": size,
                "sha256": resource.sha256,
                "width": receipt["width"],
                "height": receipt["height"],
                "previewUrl": base,
                "downloadUrl": base + "?download=1",
                "planId": chain.plan_id if "revisionJobId" in request else request["planId"],
                "receiptSha256": digest,
            }
            if receipt.get("watermark") != state.get("watermark"):
                raise ValueError("Watermark record mismatch")
            if state.get("watermark") is not None:
                state["artifact"]["watermark"] = state["watermark"]
            if narration is not None:
                state["artifact"].update(
                    narrationTextUrl=f"/api/creation/jobs/{state['jobId']}/narration-text",
                    narrationTextSha256=receipt["files"]["narration.txt"],
                )
            if mode != "none":
                assert isinstance(subtitles, dict)
                subtitle_path = self.safe(directory / "result/subtitles.srt")
                subtitle_hash = receipt["files"]["subtitles.srt"]
                if hash_file(subtitle_path) != subtitle_hash:
                    raise ValueError("Subtitle file changed")
                state["artifact"].update(
                    subtitleMode=mode,
                    subtitleCueCount=subtitles["cueCount"],
                    subtitleSha256=subtitle_hash,
                    subtitleUrl="/api/creation/jobs/" + state["jobId"] + "/subtitles",
                )
                if "burnedCueCount" in subtitles:
                    state["artifact"]["subtitleBurnedCueCount"] = burned_count
        state["resultReceiptSha256"] = digest
        return state

    def render_engine(self, directory: Path) -> FfmpegCreationRenderer:
        # Ephemeral only: a poll on another server, or after a restart, has no
        # observer. The OS writer lock and normal receipt checks remain authoritative.
        def report(stage: str, completed: int, total: int) -> None:
            if (
                stage not in ("clips", "encoding", "verifying")
                or type(completed) is not int
                or type(total) is not int
                or not 0 <= completed <= total
                or total == 0
                or (stage != "clips" and completed != total)
            ):
                return
            with self._render_lock:
                self._render_progress[directory.name] = {
                    "stage": stage,
                    "completedClips": completed,
                    "totalClips": total,
                }

        async def witnesses(selection_digest: str) -> dict[int, tuple[str, int]]:
            request = self.read(directory / "request.json")["request"]
            if request.get("planId") not in (None, "highlight-evidence"):
                return {}
            selection = self.safe(directory / "selection")
            if (
                self.read(selection / "edit-decision.json").get("selectedPlan")
                != "highlight-evidence"
            ):
                return {}
            edl, _, digest = read_creation(selection)
            if digest != selection_digest:
                raise ValueError("Highlight evidence belongs to a different selection")
            project_reference = self.read(directory / "status.json")["projectId"]
            rows = edl["segments"]
            timelines = await publication_jobs._source_timelines(
                self.project(project_reference), rows
            )
            return publication_jobs.single_highlight_witnesses(rows, timelines)

        return FfmpegCreationRenderer(
            self.repository, progress=report, highlight_witnesses=witnesses
        )

    def execute(
        self,
        directory: Path,
        state: dict[str, Any],
        request: dict[str, Any],
        project: Path,
        owner: ProjectWriterLock,
    ) -> None:
        try:
            state["status"] = "running"
            self.save(directory / "status.json", state)
            chain = None
            if state["kind"] == "revision" or "revisionJobId" in request:
                chain = load_chain(self, state["parentJobId"], request.get("planId"))
                if chain.digest != self.read(directory / "request.json")["parentReceiptSha256"]:
                    raise ValueError("Parent receipt changed")

            async def check_sources() -> None:
                source_request = (
                    self.read(self.directory(chain.root_id) / "request.json")["request"]
                    if chain is not None
                    else request
                    if state["kind"] == "plan"
                    else self.read(self.directory(state["parentJobId"]) / "request.json")["request"]
                )
                store = await SqliteTimelineStore.open(project, read_only=True)
                try:
                    for run_id in source_request["runIds"]:
                        run = await store.load_run(run_id)
                        if self.root.is_relative_to(resolve_existing(run.asset.source_path.parent)):
                            raise ValueError("Job root is inside an input media directory")
                finally:
                    await store.close()

            if state["kind"] not in ("publication", "package", "narration"):
                asyncio.run(check_sources())
            if state["kind"] == "narration":
                asyncio.run(narration_jobs.generate(self, directory, request))
            elif state["kind"] == "plan" and "manualClips" in request:
                asyncio.run(self._save_manual_plan(directory, project, request))
            elif state["kind"] == "plan" and "reasoningPreparedHash" in request:
                from gamingcreator.ui.plan_reasoning_jobs import save_plan

                save_plan(self, directory, request)
            elif state["kind"] == "plan":
                plan_inputs: dict[str, Any] = {
                    target: request[source]
                    for source, target in (
                        ("clipRanges", "clip_ranges"),
                        ("campaignRules", "campaign_rules"),
                        ("campaignNotes", "campaign_notes"),
                        ("template", "template"),
                    )
                    if source in request
                }
                if "creatorFeedback" in request:
                    plan_inputs["creator_feedback"] = CreatorStructureChoice.from_json(
                        request["creatorFeedback"]
                    )
                asyncio.run(
                    execute_plan_creation(
                        project,
                        request["runIds"],
                        directory / "input/brief.json",
                        directory / "result",
                        list(request.get("eventIds", [])),
                        request["fps"],
                        None,
                        preferences=self._preferences(directory),
                        edit_kinds=self._edit_habits(directory),
                        repository=self.repository,
                        **plan_inputs,
                    )
                )
            elif state["kind"] == "package":
                asyncio.run(package_jobs.save_package(self, directory, request))
            elif state["kind"] == "publication":
                asyncio.run(publication_jobs.save_publication(self, directory, request))
            elif state["kind"] == "revision":
                assert chain is not None
                save_revision(self, directory, request, chain)
            elif "revisionJobId" in request:
                assert chain is not None
                asyncio.run(
                    render_revision(self, directory, request, chain, state.get("watermark"))
                )
            else:
                parent = self.directory(state["parentJobId"])
                stored = self.read(directory / "request.json")
                if (
                    hash_file(self.safe(parent / "result/receipt.json"))
                    != stored["parentReceiptSha256"]
                ):
                    raise ValueError("Parent receipt changed")
                report = self.plan_report(parent)
                edl = select_edit_decision(report, request["planId"])
                write_creation(
                    directory / "selection",
                    {"plans.json": report, "edit-decision.json": edl},
                    (project,),
                )
                from gamingcreator.domain.creation_presentation import PresentationOptions

                render_options: dict[str, Any] = {}
                if request.get("adCaptionFallback"):
                    render_options["use_ad_caption_fallback"] = True
                from gamingcreator.infrastructure.asr_words import parse_word_highlight_bindings

                word_on, bindings = parse_word_highlight_bindings(request)
                if word_on and bindings:
                    render_options["asr_word_bindings"] = bindings
                asyncio.run(
                    execute_render_creation(
                        project,
                        directory / "selection",
                        directory / "result",
                        self.render_engine(directory),
                        request["width"],
                        request["height"],
                        subtitle_mode=request.get("subtitleMode", "none"),
                        watermark=state.get("watermark"),
                        presentation=PresentationOptions.from_request(request),
                        **render_options,
                    )
                )
            receipt_path = directory / "result/receipt.json"
            receipt = self.read(receipt_path)
            receipt.update(
                jobId=state["jobId"], requestDigest=self.read(directory / "request.json")["digest"]
            )
            self.save(receipt_path, receipt)
            state = self.verify(directory, state)
            state["status"] = "completed"
        except asyncio.CancelledError:
            state["status"] = "interrupted"
            state["error"] = {"code": "creation.cancelled", "message": "本地旁白生成已取消。"}
        except Exception as error:
            state["status"] = "failed"
            state["error"] = {
                "code": "creation.execution_failed",
                "message": "创作任务失败，请检查素材与方案后用新请求重试。",
            }
            if isinstance(error, AppError) and error.code in (
                "media.file_limit",
                "media.scratch_limit",
                "media.disk_space",
                "narration.over_limit",
            ):
                state["error"] = {"code": error.code, "message": error.message}
            if state["kind"] == "narration" and "segment" in request:
                from gamingcreator.ui.narration_segment_jobs import SegmentNarrationError

                if isinstance(error, SegmentNarrationError):
                    state["error"] = {"code": "creation.narration_segment", "message": str(error)}
        finally:
            state["updatedAt"] = datetime.now(UTC).isoformat()
            try:
                if state["kind"] == "narration":
                    with self.narration_lock:
                        if (
                            directory.name in self.narration_cancel_requests
                            or (directory / "cancel-requested.json").exists()
                        ) and (state["status"] == "completed" or "segment" in request):
                            state["status"] = "interrupted"
                            state.pop("narrationAsset", None)
                            # A cancelled asset is never attachable; drop its owned files.
                            with suppress(Exception):
                                shutil.rmtree(self.safe(directory / "result"))
                            state["error"] = {
                                "code": "creation.cancelled",
                                "message": "本地旁白生成已取消。",
                            }
                        self.save(directory / "status.json", state)
                        self.narration_contexts.pop(directory.name, None)
                        self.narration_cancel_requests.discard(directory.name)
                else:
                    self.save(directory / "status.json", state)
            finally:
                with self._render_lock:
                    self._render_progress.pop(directory.name, None)
                owner.close()

    def get(self, job_id: str, *, include_receipt: bool = False) -> dict[str, Any]:
        directory = self.directory(job_id)
        state = self.read(directory / "status.json")
        if state["status"] in {"pending", "running"}:
            owner = ProjectWriterLock(directory)
            try:
                owner.acquire()
            except AppError as error:
                if error.code != "storage.writer_busy":
                    raise
            else:
                try:
                    state = self.read(directory / "status.json")
                    if state["status"] in {"pending", "running"}:
                        try:
                            if (directory / "cancel-requested.json").exists():
                                raise ValueError("Cancellation was accepted before the crash")
                            state = self.verify(directory, state)
                            state["status"] = "completed"
                        except Exception:
                            state["status"] = "interrupted"
                            state.pop("narrationAsset", None)
                            state["error"] = {
                                "code": "creation.interrupted",
                                "message": "任务执行已中断，请用新请求重新创建。",
                            }
                        state["updatedAt"] = datetime.now(UTC).isoformat()
                        self.save(directory / "status.json", state)
                finally:
                    owner.close()
        if state["status"] == "completed":
            try:
                state = self.verify(directory, state)
            except Exception as error:
                state["status"] = "failed"
                message = "任务产物已更改，不能预览或下载。"
                detail = str(error)
                if "平台包文件" in detail:
                    message = f"任务产物已更改，不能预览或下载：{detail}"
                state["error"] = {
                    "code": "creation.artifact_invalid",
                    "message": message,
                }
                state.pop("artifact", None)
                state.pop("editor", None)
                state.pop("package", None)
                state.pop("publication", None)
                state.pop("publicationArtifacts", None)
        state.pop("renderProgress", None)
        if state["status"] == "running" and state["kind"] == "render" and state["jobId"] == job_id:
            with self._render_lock:
                progress = self._render_progress.get(job_id)
                if progress is not None:
                    state["renderProgress"] = progress.copy()
        if state["status"] == "completed" and (
            include_receipt or (state["kind"] == "plan" and state["brief"]["contentType"] == "ad")
        ):
            return state
        return {key: value for key, value in state.items() if key != "resultReceiptSha256"}

    def _projection_identity(self, directory: Path, state: dict[str, Any]) -> dict[str, Any]:
        """Verify persisted identity without opening media artifacts."""
        stored = self.read(directory / "request.json")
        canonical = json.dumps(
            {"kind": state["kind"], "request": stored["request"]},
            sort_keys=True,
            ensure_ascii=False,
        )
        if (
            state["jobId"] != directory.name
            or hashlib.sha256(canonical.encode()).hexdigest() != stored["digest"]
        ):
            raise ValueError("Invalid persisted job identity")
        if state["status"] == "completed":
            path = self.safe(directory / "result/receipt.json")
            receipt = self.read(path)
            kind = state["kind"]
            schema = "creation-receipt-v1" if kind == "plan" else f"creation-{kind}-receipt-v1"
            if kind == "revision":
                schema = revision_receipt_schema(stored["request"])
            schemas = package_jobs.RECEIPT_SCHEMAS if kind == "package" else (schema,)
            parent_field = {
                "publication": "parentRenderReceiptSha256",
                "package": "parentPublicationReceiptSha256",
            }.get(kind)
            if (
                receipt.get("schemaVersion") not in schemas
                or (kind not in {"plan", "revision"} and receipt.get("status") != "completed")
                or (parent_field and receipt.get(parent_field) != stored["parentReceiptSha256"])
            ):
                raise ValueError("Receipt parent identity changed")
            if (
                hash_file(path) != state.get("resultReceiptSha256")
                or receipt.get("jobId") != directory.name
                or receipt.get("requestDigest") != stored["digest"]
            ):
                raise ValueError("Receipt identity changed")
        return stored

    def packages(self, publication_id: str, project_id: str) -> dict[str, Any]:
        self.project(project_id)
        directory = self.directory(publication_id)
        parent = self.read(directory / "status.json")
        if (
            parent.get("kind") != "publication"
            or parent.get("status") != "completed"
            or parent.get("projectId") != project_id
        ):
            raise ValueError("Expected completed publication in this project")
        stored_parent = self._projection_identity(directory, parent)
        render_id = stored_parent["request"]["renderJobId"]
        render_dir = self.directory(render_id)
        render = self.read(render_dir / "status.json")
        if (
            render.get("kind") != "render"
            or render.get("status") != "completed"
            or render.get("projectId") != project_id
            or parent.get("parentJobId") != render_id
            or stored_parent["parentReceiptSha256"] != render.get("resultReceiptSha256")
            or stored_parent["request"]["expectedRenderReceiptSha256"]
            != render.get("resultReceiptSha256")
        ):
            raise ValueError("Publication parent identity changed")
        self._projection_identity(render_dir, render)
        digest = parent["resultReceiptSha256"]
        rows = []
        for state in self._statuses():
            if (
                state.get("projectId") != project_id
                or state.get("kind") != "package"
                or state.get("parentJobId") != publication_id
            ):
                continue
            target = state.pop("directory")
            stored = self._projection_identity(target, state)
            request = stored["request"]
            if (
                request.get("publicationJobId") != publication_id
                or request.get("expectedPublicationReceiptSha256") != digest
                or stored.get("parentReceiptSha256") != digest
            ):
                raise ValueError("Package parent identity changed")
            if state["status"] in {"pending", "running"}:
                state = self.get(state["jobId"])
            rows.append(
                {
                    **{
                        key: state.get(key)
                        for key in ("jobId", "status", "createdAt", "updatedAt", "error")
                    },
                    "parentJobId": publication_id,
                    "parentReceiptSha256": digest,
                    "profile": request["profile"],
                    "platform": request["profile"]["Platform"],
                }
            )
        rows.sort(key=lambda row: (row["createdAt"], row["jobId"]))
        return {
            "publicationJobId": publication_id,
            "publicationReceiptSha256": digest,
            "jobs": rows,
        }

    def package(self, job_id: str) -> dict[str, Any]:
        state = self.get(job_id)
        if state["kind"] != "package" or state["status"] != "completed":
            error = state.get("error") or {}
            if error.get("code") == "creation.artifact_invalid":
                raise fail(
                    "creation.artifact_invalid",
                    str(error.get("message") or "任务产物已更改，不能预览或下载。"),
                    True,
                )
            raise ValueError("Package unavailable")
        package = dict(state["package"])
        if package["profile"]["Platform"] == "douyin":
            facts = package["validation"]["facts"]
            size = package["artifacts"]["video.mp4"]["sizeBytes"]
            rate = facts["fps"]
            package["douyinSingleFile"] = (
                single_policy(size, facts["frames"], rate["numerator"], rate["denominator"])
                if type(facts["sizeBytes"]) is int and size == facts["sizeBytes"]
                else "invalid"
            )
        return package

    def package_file(self, job_id: str, name: str) -> MediaResource:
        return package_jobs.resource(self, job_id, name)

    def publication(self, job_id: str) -> dict[str, Any]:
        return publication_jobs.snapshot(self, job_id)

    def publication_file(self, job_id: str, name: str) -> MediaResource:
        return publication_jobs.resource(self, job_id, name)

    def _check_revision_guard(self, request: dict[str, Any], project_id: str) -> None:
        """Compare direct children while holding the job registration lock."""
        from gamingcreator.ui.creation_budget_scope import request_digest

        parent = request["parentJobId"]
        plan = request["planId"]
        children = []
        for state in self._statuses():
            if state.get("kind") != "revision" or state.get("parentJobId") != parent:
                continue
            directory = state["directory"]
            stored = self.read(directory / "request.json")
            saved = stored["request"]
            if stored["digest"] != request_digest("revision", saved):
                raise fail("creation.conflict", "已有版本的登记信息已变化。", True)
            if saved["planId"] != plan:
                continue
            if (
                state["projectId"] != project_id
                or saved["parentJobId"] != parent
                or stored["parentReceiptSha256"] != request["expectedParentReceiptSha256"]
            ):
                raise fail("creation.conflict", "无法核对同源版本，请检查原方案。", True)
            if state["status"] in {"pending", "running"}:
                # Reconcile an orphan without treating an active worker as a failed save.
                self.get(directory.name)
                state = self.read(directory / "status.json")
                if state["status"] in {"pending", "running"}:
                    raise fail("creation.revision_busy", "同一方案正在保存，请稍后再试。", True)
            if state["status"] == "completed":
                self._projection_identity(directory, state)
                children.append(
                    (state["createdAt"], directory.name, state["resultReceiptSha256"], saved)
                )
        guard = request.get("revisionGuard", "new")
        if not children:
            if guard != "new":
                raise fail("creation.conflict", "对照版本已变化，请重新保存。", True)
            return
        children.sort()
        intent = {k: v for k, v in request.items() if k not in ("requestId", "revisionGuard")}
        token = request_digest(
            "revision", {"intent": intent, "versions": [c[:3] for c in children]}
        )
        if guard == token:
            return
        _, job_id, _, latest = children[-1]
        groups = {
            "镜头顺序、时长或速度": ("clips",),
            "素材": ("replacements", "insertions", "sourceExtensionRunId"),
            "字幕": ("subtitleOverrides",),
            "声音": ("audioMix", "narration"),
            "图层": ("overlays",),
            "版本保护": ("versionProtection",),
        }
        raise RevisionConflict(
            {
                "parentJobId": parent,
                "planId": plan,
                "jobId": job_id,
                "revisionGuard": token,
                "savedClips": len(latest["clips"]),
                "draftClips": len(request["clips"]),
                "differences": [
                    name
                    for name, keys in groups.items()
                    if any(latest.get(key) != request.get(key) for key in keys)
                ],
            }
        )

    def edit(self, job_id: str, plan_id: str) -> dict[str, Any]:
        return editor(load_chain(self, job_id, plan_id), job_id, include_candidate_topics=True)

    def _enterprise_dir(self) -> Path:
        path = self.root / "enterprise"
        path.mkdir(exist_ok=True)
        (path / "teams").mkdir(exist_ok=True)
        (path / "audit").mkdir(exist_ok=True)
        return path

    def _team_path(self, project_id: str) -> Path:
        from gamingcreator.application.enterprise import project_team_key

        return self._enterprise_dir() / "teams" / f"{project_team_key(project_id)}.json"

    def _audit_path(self, project_id: str) -> Path:
        from gamingcreator.application.enterprise import project_team_key

        return self._enterprise_dir() / "audit" / f"{project_team_key(project_id)}.jsonl"

    def team(self, project_id: object) -> dict[str, Any] | None:
        """Team for one project; falls back read-only to the pre-T10 global file if needed."""
        self.project(project_id)
        path = self._team_path(str(project_id))
        if path.is_file():
            return self.read(path)
        legacy = self.root / "enterprise-team.json"
        return self.read(legacy) if legacy.is_file() else None

    @contextmanager
    def root_writer(self) -> Iterator[None]:
        """The creations-root writer lock, waited for briefly like job registration does."""
        lock = ProjectWriterLock(self.root)
        for attempt in range(100):
            try:
                lock.acquire()
                break
            except AppError as error:
                if error.code != "storage.writer_busy" or attempt == 99:
                    raise
                time.sleep(0.01)
        try:
            yield
        finally:
            lock.close()

    @staticmethod
    def team_snapshot(team: dict[str, Any] | None) -> dict[str, Any]:
        return {
            "team": team,
            "revisionSha256": package_reviews.fingerprint(team) if team is not None else None,
        }

    def set_team(
        self, project_id: object, value: object, actor: object, *, expected: object = ...
    ) -> dict[str, Any]:
        from gamingcreator.application.enterprise import PERMISSIONS, role_of, validate_team

        self.project(project_id)
        project = str(project_id)
        with self.root_writer():
            current = self.team(project)
            try:
                team = validate_team(value)
                if (
                    current is not None
                    and role_of(current, str(actor)) not in PERMISSIONS["edit_team"]
                ):
                    raise PermissionError("只有负责人可以修改团队设置。")
                if current is None and role_of(team, str(actor)) != "owner":
                    raise PermissionError("创建团队的人必须是负责人。")
            except (PermissionError, ValueError) as error:
                raise fail("enterprise.input", str(error)) from error
            # HTTP always supplies the viewed revision; None means no team existed.
            if expected is not ... and expected != self.team_snapshot(current)["revisionSha256"]:
                raise fail(
                    "enterprise.team_conflict",
                    "团队设置已更新。请重新读取并核对成员、审核要求和品牌词后再保存。",
                    True,
                )
            self.save(self._team_path(project), team)
            self._append_audit(
                project,
                {
                    "kind": "team_change",
                    "at": datetime.now(UTC).isoformat(),
                    "projectId": project,
                    "actor": str(actor),
                    "actorSelfReported": True,
                    "action": "set_team",
                    "before": current,
                    "after": team,
                    "note": "操作人姓名自报，不是登录账号",
                },
            )
            return team

    def review(
        self,
        package_job_id: str,
        actor: object,
        action: object,
        comment: object,
        *,
        expected: object = None,
    ) -> dict[str, Any]:
        from gamingcreator.application.enterprise import apply_review, check_brand

        package_job_id = identity(package_job_id)
        if (
            not isinstance(actor, str)
            or not isinstance(action, str)
            or not isinstance(comment, str)
        ):
            raise fail("enterprise.review", "请提供有效审核成员、操作和意见。")
        with self.root_writer():
            binding = package_reviews.binding(self, package_job_id)
            project = binding["projectId"]
            team = self.team(project)
            if team is None:
                raise fail("enterprise.input", "请先设置该项目的团队成员。")
            texts = self._package_texts(package_job_id)
            record = package_reviews.load(self, project, package_job_id, binding)
            if expected is not None and expected != package_reviews.fingerprint(
                [binding, team, record]
            ):
                raise fail("enterprise.review", "发布包、团队或审核进度已变化，请刷新后核对。")
            if record and record["state"] == "unbound":
                record = None
            if record:
                record.pop("legacyEvents", None)
            when = datetime.now(UTC).isoformat()
            try:
                updated = apply_review(
                    team,
                    record,
                    actor,
                    action,
                    comment,
                    check_brand(team, texts),
                    when,
                )
            except (PermissionError, ValueError) as error:
                raise fail("enterprise.review", str(error)) from error
            package_reviews.save(self, binding, updated)
            last = updated["events"][-1]
            self._append_audit(
                project,
                {
                    "kind": "review",
                    "at": when,
                    "projectId": project,
                    "packageJobId": package_job_id,
                    "actor": str(actor),
                    "actorSelfReported": True,
                    "action": str(action),
                    "state": updated["state"],
                    "comment": last.get("comment") or "",
                    "brandIssues": list(last.get("brandIssues") or []),
                    "note": "操作人姓名自报，不是登录账号",
                },
            )
            return updated

    def _package_texts(self, package_job_id: str) -> dict[str, str]:
        # Callers already checked the package and all artifacts to build the review binding.
        result = self.safe(self.directory(package_job_id) / "result")
        return {
            "标题": (result / "title.txt").read_text(encoding="utf-8"),
            "简介": (result / "description.txt").read_text(encoding="utf-8"),
            "标签": " ".join(json.loads((result / "tags.json").read_text(encoding="utf-8"))),
        }

    def publish_blockers(self, package_job_id: str) -> list[str]:
        from gamingcreator.application.enterprise import check_brand, publish_blockers

        package_job_id = identity(package_job_id)
        binding = package_reviews.binding(self, package_job_id)
        project = binding["projectId"]
        team = self.team(project)
        if team is None or not team["reviewRequired"]:
            return []
        record = package_reviews.load(self, project, package_job_id, binding)
        issues = check_brand(team, self._package_texts(package_job_id))
        return publish_blockers(team, record, issues)

    def review_state(self, package_job_id: str) -> dict[str, Any] | None:
        binding = package_reviews.binding(self, identity(package_job_id))
        return package_reviews.load(self, binding["projectId"], package_job_id, binding)

    def package_review_context(self, project_id: str | None, package_job_id: str) -> dict[str, Any]:
        from gamingcreator.application.enterprise import check_brand, publish_blockers

        state = self.read(self.directory(package_job_id) / "status.json")
        if project_id is None:
            project_id = str(state["projectId"])
        team = self.team(project_id)
        if state["projectId"] != project_id or state["kind"] != "package":
            raise fail("creation.not_found", "当前项目找不到这个发布包。")
        if state["status"] != "completed":
            raise fail("enterprise.input", "发布包尚未完成。")
        binding = package_reviews.binding(self, package_job_id)
        record = package_reviews.load(self, project_id, package_job_id, binding)
        issues = check_brand(team, self._package_texts(package_job_id)) if team else []
        return {
            "team": team,
            "review": record,
            "reviewToken": package_reviews.fingerprint([binding, team, record]),
            "brandIssues": issues,
            "blockers": publish_blockers(team, record, issues),
        }

    def _append_audit(self, project_id: str, row: dict[str, Any]) -> None:
        path = self._audit_path(project_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")

    def audit_rows(self, project_id: object) -> list[dict[str, Any]]:
        from gamingcreator.application.enterprise import review_events_as_audit
        from gamingcreator.ui.enterprise_audit import load_audit, read_history, reconcile_reviews

        self.project(project_id)
        project = str(project_id)
        appended = load_audit(self, project)
        from_reviews: list[dict[str, Any]] = []
        for directory in self.jobs.iterdir():
            if not directory.is_dir() or re.fullmatch("[0-9a-f]{32}", directory.name) is None:
                continue
            try:
                state = self.read(directory / "status.json")
            except (OSError, ValueError, AppError):
                continue
            if state.get("kind") != "package" or state.get("projectId") != project:
                continue
            record = read_history(self, project, directory.name)
            if record:
                if "legacyEvents" in record:
                    old = {"state": "unbound", "events": record["legacyEvents"]}
                    from_reviews.extend(review_events_as_audit(project, directory.name, old))
                from_reviews.extend(review_events_as_audit(project, directory.name, record))
        return reconcile_reviews(project, appended, from_reviews)

    def export_audit(self, project_id: object, fmt: object) -> tuple[str, str, str]:
        from gamingcreator.application.enterprise import audit_as_csv, audit_as_json

        rows = self.audit_rows(project_id)
        if fmt == "csv":
            return audit_as_csv(rows), "enterprise-audit.csv", "text/csv; charset=utf-8"
        if fmt == "json":
            return audit_as_json(rows), "enterprise-audit.json", "application/json; charset=utf-8"
        raise fail("enterprise.input", "审计导出格式只能是 json 或 csv。")

    def entitlement_selection(self) -> dict[str, Any] | None:
        from gamingcreator.infrastructure.entitlement_usage import load_selection

        return load_selection(self.root)

    def select_plan(self, plan: object) -> dict[str, Any]:
        from gamingcreator.application.entitlements import PLANS

        if not isinstance(plan, str) or plan not in PLANS:
            raise fail("entitlement.input", "未知套餐。")
        selection = {
            "plan": plan,
            "selectedAt": datetime.now(UTC).isoformat(),
            "billing": "none-local-evaluation",
        }
        with self.root_writer():
            # Materialize the response first: a broken usage ledger must not
            # leave a plan change behind an error response.
            self.entitlement_selection()  # Never overwrite an unreadable prior selection.
            result = self._entitlement_snapshot(selection, None)
            self.save(self.root / "entitlement.json", selection)
            return result

    def _statuses(self) -> list[dict[str, Any]]:
        states = []
        for directory in self.jobs.iterdir():
            if directory.is_dir() and re.fullmatch("[0-9a-f]{32}", directory.name):
                try:
                    states.append({**self.read(directory / "status.json"), "directory": directory})
                except (OSError, ValueError, AppError):
                    continue
        return states

    def _quota_statuses(self) -> list[dict[str, Any]]:
        states = self._statuses()
        for state in states:
            if state.get("status") != "pending" or state.get("kind") not in {"render", "package"}:
                continue
            try:
                request = self.read(state["directory"] / "request.json")["request"]
                registration = self.safe(self.root / (identity(request["requestId"]) + ".json"))
                if not registration.exists():
                    # Registration precedes worker startup. Let get reconcile a crash before it.
                    state["status"] = self.get(state["jobId"])["status"]
            except (OSError, ValueError, KeyError, TypeError, AppError):
                continue
        return states

    def entitlement_summary(self, project_id: str | None = None) -> dict[str, Any]:
        return self._entitlement_snapshot(self.entitlement_selection(), project_id)

    def _entitlement_snapshot(
        self, selection: dict[str, Any] | None, project_id: str | None
    ) -> dict[str, Any]:
        from gamingcreator.application.entitlements import month_key, renders_this_month, summary
        from gamingcreator.infrastructure.entitlement_usage import (
            analysis_usage_this_month,
            preparation_minutes_this_month,
        )

        now = datetime.now(UTC).isoformat()
        month = month_key(now)
        used = renders_this_month(self._statuses(), now)
        preparation = preparation_minutes_this_month(self.root, now)
        result = summary(
            selection,
            used,
            preparation_minutes_used=preparation,
        )
        result["usageMonth"] = month
        try:
            analysis_us, analysis_count = analysis_usage_this_month(self.root, now)
            result["analysisMinutesThisMonth"] = round(analysis_us / 60_000_000, 2)
            result["analysisRunsThisMonth"] = analysis_count
        except AppError:
            result["analysisQuotaUnavailable"] = True
        if project_id is not None:
            from gamingcreator.ui.service import project_completed_usage

            project = self.project(project_id)
            try:
                result["analysisUsage"] = asyncio.run(project_completed_usage(project, month))
            except AppError:
                result["analysisUsageUnavailable"] = True
        return result

    def check_entitlement(self, kind: str, request: dict[str, Any]) -> None:
        from gamingcreator.application.entitlements import (
            EntitlementError,
            renders_this_month,
            require_package_platform,
            require_render,
        )

        selection = self.entitlement_selection()
        try:
            if kind == "render":
                used = renders_this_month(self._quota_statuses(), datetime.now(UTC).isoformat())
                require_render(selection, used)
            elif kind == "package":
                profile = request.get("profile")
                if not isinstance(profile, dict):
                    raise fail("creation.input", "平台设置无效。")
                # One finished video, many copy versions: platforms count per render.
                states = self._quota_statuses()
                render_of = {
                    s["directory"].name: s.get("parentJobId")
                    for s in states
                    if s.get("kind") == "publication"
                }
                target = render_of.get(str(request.get("publicationJobId")))
                platforms = set()
                for state in states:
                    if (
                        state.get("kind") == "package"
                        and target is not None
                        and render_of.get(str(state.get("parentJobId"))) == target
                        and state.get("status") in ("pending", "running", "completed")
                    ):
                        stored = self.read(state["directory"] / "request.json")["request"]
                        platforms.add(stored["profile"].get("Platform"))
                require_package_platform(selection, platforms, str(profile.get("Platform")))
        except EntitlementError as error:
            raise fail("entitlement.denied", str(error)) from error

    def feedback(self, project_id: str) -> dict[str, object]:
        """Read-only usage statistics from saved records; videos are not re-hashed here.

        A project-level cache under ``feedback-cache/`` is keyed by the SHA-256 of all
        contributing file contents (not mtime/TTL). Cache hits still re-read those bytes to
        verify the fingerprint, but skip JSON parse and summarization.
        """
        self.project(project_id)
        fingerprint, records = self._feedback_scan(project_id)
        cache_dir = self.root / "feedback-cache"
        cache_dir.mkdir(exist_ok=True)
        cache_path = cache_dir / (hashlib.sha256(project_id.encode("utf-8")).hexdigest() + ".json")
        try:
            if cache_path.is_file():
                cached = self.read(cache_path)
                if (
                    cached.get("schemaVersion") == "creation-feedback-cache-v1"
                    and cached.get("projectId") == project_id
                    and cached.get("fingerprint") == fingerprint
                    and isinstance(cached.get("summary"), dict)
                ):
                    summary: dict[str, object] = cached["summary"]
                    return summary
        except (OSError, ValueError, AppError):
            pass  # Corrupt cache must not block statistics.
        summary = summarize_feedback(records)
        try:
            self.save(
                cache_path,
                {
                    "schemaVersion": "creation-feedback-cache-v1",
                    "projectId": project_id,
                    "fingerprint": fingerprint,
                    "summary": summary,
                },
            )
        except (OSError, ValueError, AppError):
            pass  # Statistics remain available even when the cache cannot be written.
        return summary

    def _feedback_scan(self, project_id: str) -> tuple[str, list[dict[str, Any]]]:
        """Return content fingerprint and parsed records for one project."""
        digest = hashlib.sha256()
        digest.update(project_id.encode("utf-8"))
        records: list[dict[str, Any]] = []
        for directory in sorted(self.jobs.iterdir(), key=lambda item: item.name):
            if not directory.is_dir() or re.fullmatch("[0-9a-f]{32}", directory.name) is None:
                continue
            try:
                payload = self._feedback_job_payload(directory, project_id)
            except (OSError, ValueError, AppError):
                continue  # An unreadable record is left out of the statistics, not guessed.
            if payload is None:
                continue
            job_digest, record = payload
            digest.update(directory.name.encode("ascii"))
            digest.update(bytes.fromhex(job_digest))
            records.append(record)
        return digest.hexdigest(), records

    def _feedback_job_payload(
        self, directory: Path, project_id: str
    ) -> tuple[str, dict[str, Any]] | None:
        """Hash and parse one completed job; ``None`` if it is out of scope for this project."""
        status_path = directory / "status.json"
        request_path = directory / "request.json"
        status_bytes = retry_file_sharing(lambda: status_path.read_bytes(), reading=True)
        state = json.loads(status_bytes.decode("utf-8"))
        if not isinstance(state, dict):
            raise ValueError("Invalid job document")
        if state.get("projectId") != project_id or state.get("status") != "completed":
            return None
        request_bytes = retry_file_sharing(lambda: request_path.read_bytes(), reading=True)
        request_document = json.loads(request_bytes.decode("utf-8"))
        if not isinstance(request_document, dict):
            raise ValueError("Invalid job document")
        parts = [b"status.json", status_bytes, b"request.json", request_bytes]
        record: dict[str, Any] = {
            "jobId": directory.name,
            "kind": state.get("kind"),
            "status": state.get("status"),
            "createdAt": state.get("createdAt", ""),
            "request": request_document.get("request", {}),
        }
        if record["kind"] == "plan":
            plans_path = directory / "result/plans.json"
            plans_bytes = retry_file_sharing(lambda: plans_path.read_bytes(), reading=True)
            plans_document = json.loads(plans_bytes.decode("utf-8"))
            if not isinstance(plans_document, dict):
                raise ValueError("Invalid job document")
            if "creatorFeedback" in record["request"] or plans_document.get("ordering", {}).get(
                "creatorFeedback"
            ):
                self.verify(directory, dict(state))
                receipt_bytes = read_bounded(self.safe(directory / "result/receipt.json"))
                receipt = json.loads(receipt_bytes)
                if hashlib.sha256(receipt_bytes).hexdigest() != state.get(
                    "resultReceiptSha256"
                ) or (receipt["files"]["plans.json"] != hashlib.sha256(plans_bytes).hexdigest()):
                    raise ValueError("Feedback report changed during scan")
                parts.extend([b"result/receipt.json", receipt_bytes])
            parts.extend([b"result/plans.json", plans_bytes])
            record["plans"] = plans_document.get("plans", [])
        elif record["kind"] == "revision":
            root_path = directory / "result/revision.json"
            edl_path = directory / "result/edit-decision.json"
            root_bytes = retry_file_sharing(lambda: root_path.read_bytes(), reading=True)
            edl_bytes = retry_file_sharing(lambda: edl_path.read_bytes(), reading=True)
            root_document = json.loads(root_bytes.decode("utf-8"))
            edl_document = json.loads(edl_bytes.decode("utf-8"))
            if not isinstance(root_document, dict) or not isinstance(edl_document, dict):
                raise ValueError("Invalid job document")
            parts.extend(
                [b"result/revision.json", root_bytes, b"result/edit-decision.json", edl_bytes]
            )
            record["root"] = root_document
            record["segments"] = edl_document.get("segments", [])
        job_digest = hashlib.sha256()
        for part in parts:
            job_digest.update(part)
        return job_digest.hexdigest(), record

    def _preferences(self, directory: Path) -> dict[str, int] | None:
        path = directory / "input/preferences.json"
        if not path.is_file():
            return None  # Jobs registered before feedback ordering keep template order.
        value = self.read(path)
        return {k: v for k, v in value.items() if isinstance(k, str) and type(v) is int}

    def _edit_habits(self, directory: Path) -> dict[str, int] | None:
        path = directory / "input/edit-habits.json"
        if not path.is_file():
            return None  # Pre-T9 plan jobs never applied trim suggestions.
        value = self.read(path)
        kinds = value.get("editKinds") if isinstance(value, dict) else value
        return normalize_edit_kinds(kinds)

    def timeline_export(
        self,
        job_id: str,
        plan_id: str,
        fmt: str,
        size: str = "1920x1080",
        *,
        include_music: bool = False,
    ) -> tuple[bytes, str, str]:
        from gamingcreator.ui.timeline_handoff import export_timeline

        return export_timeline(self, job_id, plan_id, fmt, size, include_music)

    def narration_script(self, job_id: str, plan_id: str) -> dict[str, object]:
        from gamingcreator.application.knowledge import search
        from gamingcreator.application.narration_script import knowledge_query
        from gamingcreator.infrastructure.knowledge_store import KnowledgeStore

        chain = load_chain(self, job_id, plan_id)
        brief = CreativeBrief.from_json(chain.report["brief"])
        knowledge = search(
            KnowledgeStore(self.repository).entries(), brief.game, knowledge_query(brief)
        )[:3]
        guide = chain.plan_id == "guide-evidence"
        showcase = chain.plan_id == "showcase"
        clips = version_clips(chain.edl, chain.root_sha)
        if guide or (showcase and brief.mandatory_topics):
            timelines = () if chain.edl.get("sourceMode") == "manual" else chain.timelines
            clips = publication_jobs.evidenced_segments(clips, timelines, showcase=showcase)
        return build_narration_script(
            brief,
            clips,
            chain.plan.frames,
            chain.plan.fps,
            knowledge,
            prefer_showcase_topics=showcase,
            evidenced_guide=guide,
            evidenced_commentary=chain.plan_id == "commentary-evidence",
            ad_plan=chain.plan_id,
        )

    def catalog(self, project_id: str, work_id: str | None = None) -> dict[str, object]:
        """List jobs from local metadata, optionally following ancestry to a single work.

        Opening a job still runs the full artifact check in ``get``; hashing every saved video
        here made the list take 30-50 seconds once a project had a few dozen renders.
        """
        self.project(project_id)
        states = []
        for path in self.jobs.iterdir():
            if not (path.is_dir() and re.fullmatch("[0-9a-f]{32}", path.name)):
                continue
            state = self.read(path / "status.json")
            if state.get("projectId") != project_id:
                continue
            if work_id is None and state["status"] in {"pending", "running"}:
                state = self.get(path.name)
            if work_id is None or state.get("jobId") == path.name:
                states.append(state)
        if work_id is not None:
            states = jobs_in_work(self, project_id, work_id, states)
            states = [
                self.get(state["jobId"]) if state["status"] in {"pending", "running"} else state
                for state in states
            ]
        states.sort(key=lambda state: state["createdAt"], reverse=True)
        summary: tuple[str, ...] = (
            "jobId",
            "kind",
            "status",
            "createdAt",
            "updatedAt",
            "projectId",
            "error",
        )
        if work_id is not None:
            summary += ("parentJobId", "platform")
        targets = recovery_targets(self, states)
        jobs = [
            {key: state[key] for key in summary if key in state}
            | targets.get(state["jobId"], {})
            | self._video_facts(state)
            | self._name(state["jobId"])
            for state in states[:100]
        ]
        return {"jobs": jobs, "truncated": len(states) > 100}

    def _name(self, job_id: str) -> dict[str, Any]:
        """The user's label for a work (J1 2026-11-11 "project naming"); not job evidence."""
        try:
            value = self.read(self.jobs / identity(job_id) / NAME_FILE)
        except (OSError, ValueError, AppError):
            return {}
        name = value.get("name") if value.get("schemaVersion") == NAME_SCHEMA else None
        return {"name": name} if isinstance(name, str) and name else {}

    def set_name(self, job_id: object, name: object) -> dict[str, Any]:
        directory = self.directory(identity(job_id))
        if not isinstance(name, str) or len(name) > NAME_MAX:
            raise ValueError(f"作品名最多 {NAME_MAX} 个字。")
        clean = "".join(c for c in name if unicodedata.category(c)[0] != "C").strip()
        path = directory / NAME_FILE
        if clean:
            self.save(path, {"schemaVersion": NAME_SCHEMA, "name": clean})
        elif path.exists():
            path.unlink()
        return {"jobId": directory.name, "name": clean}

    def _video_facts(self, state: dict[str, Any]) -> dict[str, Any]:
        """Size, frame size and length of a finished render for list display (no hashing)."""
        if state.get("kind") != "render" or state.get("status") != "completed":
            return {}
        try:
            receipt = self.read(self.directory(state["jobId"]) / "result/receipt.json")
            facts: dict[str, Any] = {
                "width": int(receipt["width"]),
                "height": int(receipt["height"]),
            }
        except (OSError, KeyError, TypeError, ValueError):
            return {}
        with suppress(KeyError, TypeError, ValueError, ZeroDivisionError):
            fps = Fraction(receipt["fpsNumerator"], receipt["fpsDenominator"])
            facts["durationSeconds"] = round(float(receipt["frames"] / fps), 2)
        size = (state.get("artifact") or {}).get("sizeBytes")
        return {"video": facts | ({"sizeBytes": size} if type(size) is int else {})}

    def video(self, job_id: str) -> MediaResource:
        state = self.get(job_id)
        if state["kind"] != "render" or state["status"] != "completed":
            raise fail("creation.conflict", "任务没有有效成片。", True)
        return MediaResource(
            self.safe(self.directory(job_id) / "result/video.mp4"),
            state["artifact"]["sha256"],
            "video/mp4",
        )

    def subtitles(self, job_id: str) -> MediaResource:
        state = self.get(job_id)
        if (
            state["kind"] != "render"
            or state["status"] != "completed"
            or "subtitleUrl" not in state.get("artifact", {})
        ):
            raise fail("creation.conflict", "任务没有有效字幕。", True)
        return MediaResource(
            self.safe(self.directory(job_id) / "result/subtitles.srt"),
            state["artifact"]["subtitleSha256"],
            "application/x-subrip; charset=utf-8",
        )

    def close(self) -> None:
        for worker in self.threads:
            worker.join(timeout=1)

    def voices(self) -> dict[str, Any]:
        return narration_jobs.voices(self.repository)

    def cancel_narration(self, job_id: str) -> dict[str, Any]:
        return narration_jobs.cancel(self, identity(job_id))

    def narration_file(self, job_id: str, name: str) -> MediaResource:
        return narration_jobs.resource(self, identity(job_id), name)

    def narration_timing(self, job_id: str, project_id: str, receipt_sha256: str) -> dict[str, Any]:
        self.project(project_id)
        return narration_jobs.timing(self, identity(job_id), project_id, receipt_sha256)

    def narration_text(self, job_id: str) -> MediaResource:
        state = self.get(job_id)
        if (
            state["kind"] != "render"
            or state["status"] != "completed"
            or "narrationTextSha256" not in state.get("artifact", {})
        ):
            raise ValueError("Completed render has no narration text")
        return MediaResource(
            self.safe(self.directory(job_id) / "result/narration.txt"),
            state["artifact"]["narrationTextSha256"],
            "text/plain; charset=utf-8",
        )
