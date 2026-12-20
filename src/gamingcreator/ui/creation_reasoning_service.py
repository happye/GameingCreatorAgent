"""Persisted text-only reasoning preparation and single-use API confirmations."""

import asyncio
import json
import re
from dataclasses import asdict
from datetime import datetime
from decimal import Decimal
from hashlib import sha256
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from gamingcreator.application import ai_budget
from gamingcreator.application.brief_reasoning import PROMPT_VERSION_V3 as BRIEF_PROMPT_VERSION_V3
from gamingcreator.application.brief_reasoning import (
    BriefSnapshot,
    brief_request,
    brief_snapshot,
    validate_brief,
)
from gamingcreator.application.budget import BudgetLedger
from gamingcreator.application.creation_mixed_actions import (
    ACTION_SCHEMAS,
    ORDERED_ACTION_SCHEMAS,
    action_operations,
    actions_request,
    actions_snapshot,
    edit_original_rows,
    validate_actions,
)
from gamingcreator.application.creation_mixed_actions import PROMPT as MIXED_ACTIONS_PROMPT
from gamingcreator.application.creation_mixed_actions import PROMPT_V3 as MIXED_ACTIONS_PROMPT_V3
from gamingcreator.application.creation_mixed_actions import PROMPT_V4 as MIXED_ACTIONS_PROMPT_V4
from gamingcreator.application.creation_mixed_actions import SCHEMA as MIXED_ACTIONS_SCHEMA
from gamingcreator.application.creation_mixed_actions import SCHEMA_V3 as MIXED_ACTIONS_SCHEMA_V3
from gamingcreator.application.creation_mixed_actions import SCHEMA_V4 as MIXED_ACTIONS_SCHEMA_V4
from gamingcreator.application.creation_mixed_proposals import (
    mixed_followup,
    mixed_replacement,
    mixed_request,
    mixed_snapshot,
    validate_mixed,
)
from gamingcreator.application.creation_overlay_proposals import (
    PROMPT_VERSION as OVERLAY_PROMPT_VERSION,
)
from gamingcreator.application.creation_overlay_proposals import (
    SCHEMA_VERSION as OVERLAY_SCHEMA_VERSION,
)
from gamingcreator.application.creation_overlay_proposals import (
    create_overlay_snapshot,
    overlay_selection,
)
from gamingcreator.application.creation_proposals import (
    SCHEMA_VERSION,
    CreationProposal,
    EditingSnapshot,
    canonical,
    clip_rows,
    create_snapshot,
    revision_for_application,
    validate_proposal,
)
from gamingcreator.application.creation_reasoning import (
    PROMPT_VERSION,
    ReasoningRequest,
    reasoning_request,
    validate_reasoning_text,
)
from gamingcreator.application.creation_replacement_proposals import SCOPED_REPLACEMENT_PROMPT
from gamingcreator.application.creation_replacements import candidate_manifest_sha
from gamingcreator.application.direction import Direction
from gamingcreator.application.effects import Effects
from gamingcreator.application.knowledge import director_knowledge, planning_knowledge
from gamingcreator.application.narration_reasoning import (
    NarrationSnapshot,
    narration_request,
    narration_snapshot,
    validate_narration,
)
from gamingcreator.application.plan_proposals import (
    PlanSnapshot,
    compile_plan_proposal,
    validate_plan_proposal,
    with_knowledge,
)
from gamingcreator.application.plan_reasoning import (
    fit_plan_context,
    plan_candidate_coverage,
    plan_reasoning_request,
    replay_plan_window,
)
from gamingcreator.application.plan_topics import with_topics
from gamingcreator.application.pricing import PriceSnapshot
from gamingcreator.application.providers import (
    CancellationContext,
    InvocationMetadata,
    ProviderStatus,
)
from gamingcreator.application.publish_copy import (
    CopySnapshot,
    copy_request,
    copy_snapshot,
    validate_copy,
)
from gamingcreator.application.storage import InvocationStatus
from gamingcreator.domain.creation import CreativeBrief
from gamingcreator.domain.creation_overlays import CreationOverlays
from gamingcreator.domain.errors import AppError
from gamingcreator.infrastructure.creation_files import write_creation
from gamingcreator.infrastructure.creation_reasoning_provider import (
    MODEL,
    DeepSeekCreationReasoningProvider,
    trusted_price_snapshot,
)
from gamingcreator.infrastructure.creation_work_store import CreationWorkStore
from gamingcreator.infrastructure.http_transport import VisionTransport
from gamingcreator.infrastructure.knowledge_store import KnowledgeStore
from gamingcreator.infrastructure.local_files import read_bounded
from gamingcreator.infrastructure.overlay_assets import OverlayAssetLibrary
from gamingcreator.infrastructure.writer_lock import ProjectWriterLock
from gamingcreator.ui.creation_budget_scope import resolve_budget_key
from gamingcreator.ui.overlay_jobs import resolve_selection
from gamingcreator.ui.revision_jobs import editable_clips as version_clips
from gamingcreator.ui.revision_jobs import load_chain, prepare_revision

if TYPE_CHECKING:
    from gamingcreator.ui.creation_jobs import CreationJobs

PREPARED_SCHEMA = "creation-reasoning-prepared-v1"
RESULT_SCHEMA = "creation-reasoning-result-v1"
OUTPUT_SCHEMA = "creation-reasoning-provider-output-v1"
CONFIRMATION_SCHEMA = "creation-reasoning-confirmation-v1"
BUDGET_SOURCE = "monthly-budget-policy"
Snapshot = (
    Effects
    | Direction
    | EditingSnapshot
    | PlanSnapshot
    | CopySnapshot
    | BriefSnapshot
    | NarrationSnapshot
)


class _OutputValidationError(ValueError):
    def __init__(self, stage: str) -> None:
        super().__init__("Provider output could not produce a usable proposal.")
        self.stage = stage


def _editing_snapshot(chain: Any, job_id: str, overlay_mode: bool | None) -> EditingSnapshot:
    parent = create_snapshot(job_id, chain.plan_id, chain.digest, chain.root_sha, chain.edl)
    overlays = getattr(chain, "overlays", CreationOverlays(()))
    if overlay_mode is False or (overlay_mode is None and not overlays.items):
        return parent
    return create_overlay_snapshot(
        parent, overlays.to_json(), [asset.public() for asset in chain.overlay_assets]
    )


def _overlay_mode(record: dict[str, Any]) -> bool:
    request = record["request"]
    pair = (request["prompt_version"], request["schema_version"])
    if pair == (PROMPT_VERSION, SCHEMA_VERSION):
        return False
    if pair == (OVERLAY_PROMPT_VERSION, OVERLAY_SCHEMA_VERSION):
        return True
    raise ValueError("Unsupported editing request version pair.")


def _proposal_overlays(
    jobs: Any,
    chain: Any,
    current: EditingSnapshot,
    response: dict[str, Any],
    revised: dict[str, Any],
) -> CreationOverlays:
    inherited = getattr(chain, "overlays", CreationOverlays(()))
    selected = (
        overlay_selection(current, response)
        if "overlaySnapshotVersion" in current.payload
        else inherited
    )
    frames = max(r["outputStartFrame"] + r["outputFrames"] for r in revised["segments"])
    return resolve_selection(
        OverlayAssetLibrary(jobs.repository), {"overlays": selected.to_json()}, inherited, frames
    )


def _jsonable(value: Any) -> Any:
    return json.loads(json.dumps(value, default=str))


def _digest(value: Any) -> str:
    return sha256(canonical(value).encode()).hexdigest()


def _write(directory: Path, name: str, document: dict[str, Any]) -> None:
    write_creation(directory, {name: document}, ())


def _read(
    directory: Path, name: str, schema: str, *, expected_sha256: str | None = None
) -> dict[str, Any]:
    receipt = json.loads(read_bounded(directory / "receipt.json"))
    raw = read_bounded(directory / name)
    digest = sha256(raw).hexdigest()
    if receipt.get("schemaVersion") != "creation-receipt-v1" or receipt.get("files") != {
        name: digest
    }:
        raise ValueError("Reasoning record hash mismatch.")
    if expected_sha256 is not None and digest != expected_sha256:
        raise ValueError("Provider output identity or result reference mismatch.")
    document = json.loads(raw)
    if not isinstance(document, dict) or document.get("schemaVersion") != schema:
        raise ValueError("Unsupported reasoning record schema.")
    return document


class _Recorder:
    def __init__(self, directory: Path) -> None:
        self.directory = directory

    async def begin_invocation(
        self,
        invocation_id: str,
        run_id: str,
        stage_id: str,
        logical_request_id: str,
        metadata: InvocationMetadata,
    ) -> None:
        _write(
            self.directory / "provider-start",
            "invocation.json",
            {
                "schemaVersion": "creation-reasoning-invocation-v1",
                "invocationId": invocation_id,
                "runId": run_id,
                "stageId": stage_id,
                "logicalRequestId": logical_request_id,
                "metadata": _jsonable(asdict(metadata)),
            },
        )

    async def finish_invocation(
        self,
        invocation_id: str,
        status: InvocationStatus,
        metadata: InvocationMetadata,
        error_code: str | None = None,
    ) -> None:
        _write(
            self.directory / "provider-finish",
            "invocation.json",
            {
                "schemaVersion": "creation-reasoning-invocation-v1",
                "invocationId": invocation_id,
                "status": status.value,
                "metadata": _jsonable(asdict(metadata)),
                "errorCode": error_code,
            },
        )


class CreationReasoningService:
    def __init__(
        self,
        jobs: "CreationJobs",
        *,
        price_snapshot: PriceSnapshot,
        transport: VisionTransport | None = None,
        timeout_seconds: float = 60,
    ) -> None:
        self.jobs = jobs
        self.price = trusted_price_snapshot(price_snapshot)
        self.transport = transport
        self.timeout_seconds = CancellationContext("validation", timeout_seconds).timeout_seconds
        self.root = jobs.safe(jobs.root / "reasoning")
        self.root.mkdir(exist_ok=True)

    def _directory(self, prepared_hash: str) -> Path:
        if not isinstance(prepared_hash, str) or not re.fullmatch("[a-f0-9]{64}", prepared_hash):
            raise ValueError("Invalid prepared hash.")
        return self.jobs.safe(self.root / prepared_hash)

    def _snapshot(
        self, job_id: str, plan_id: str, overlay_mode: bool | None = None
    ) -> tuple[EditingSnapshot, str]:
        chain = load_chain(self.jobs, job_id, plan_id)
        return (
            _editing_snapshot(chain, job_id, overlay_mode),
            chain.project_id,
        )

    def prepare(self, job_id: str, plan_id: str, instruction: str) -> dict[str, Any]:
        snapshot, project_id = self._snapshot(job_id, plan_id)
        return self._prepare(snapshot, project_id, job_id, plan_id, instruction)

    def _replacement_snapshot(
        self,
        job_id: str,
        plan_id: str,
        *,
        multi: bool = True,
        conflict_hints: bool = True,
        target_clip_id: str | None = None,
    ) -> tuple[EditingSnapshot, str]:
        from gamingcreator.application.creation_replacement_proposals import (
            multi_replacement_snapshot,
            replacement_snapshot,
            scoped_replacement_snapshot,
        )
        from gamingcreator.ui.replacement_jobs import manifest_for_chain

        chain = load_chain(self.jobs, job_id, plan_id)
        manifest, _ = manifest_for_chain(self.jobs, chain)
        parent = _editing_snapshot(chain, job_id, True)
        if target_clip_id is not None:
            return scoped_replacement_snapshot(parent, manifest, target_clip_id), chain.project_id
        snapshot = (
            multi_replacement_snapshot(parent, manifest, conflict_hints=conflict_hints)
            if multi
            else replacement_snapshot(parent, manifest)
        )
        return snapshot, chain.project_id

    def _insertion_snapshot(
        self, job_id: str, plan_id: str, *, restrict_anchors: bool = True
    ) -> tuple[EditingSnapshot, str]:
        from gamingcreator.application.creation_replacement_proposals import insertion_snapshot
        from gamingcreator.ui.replacement_jobs import manifest_for_chain

        chain = load_chain(self.jobs, job_id, plan_id)
        manifest, _ = manifest_for_chain(self.jobs, chain)
        return insertion_snapshot(
            _editing_snapshot(chain, job_id, True), manifest, restrict_anchors=restrict_anchors
        ), chain.project_id

    def prepare_insertion(self, job_id: str, plan_id: str, instruction: str) -> dict[str, Any]:
        snapshot, project_id = self._insertion_snapshot(job_id, plan_id)
        return self._prepare(snapshot, project_id, job_id, plan_id, instruction, "insertion")

    def prepare_replacement(self, job_id: str, plan_id: str, instruction: str) -> dict[str, Any]:
        snapshot, project_id = self._replacement_snapshot(job_id, plan_id)
        return self._prepare(snapshot, project_id, job_id, plan_id, instruction, "replacement")

    def prepare_scoped_replacement(
        self, job_id: str, plan_id: str, instruction: str, target_clip_id: str
    ) -> dict[str, Any]:
        snapshot, project_id = self._replacement_snapshot(
            job_id, plan_id, target_clip_id=target_clip_id
        )
        return self._prepare(snapshot, project_id, job_id, plan_id, instruction, "replacement")

    def prepare_mixed(self, job_id: str, plan_id: str, instruction: str) -> dict[str, Any]:
        snapshot, project_id = self._replacement_snapshot(job_id, plan_id)
        return self._prepare(
            actions_snapshot(snapshot, version=MIXED_ACTIONS_SCHEMA_V4),
            project_id,
            job_id,
            plan_id,
            instruction,
            "mixed",
        )

    def complete_plan_duration(self, job_id: str, plan_id: str) -> dict[str, Any]:
        from gamingcreator.ui.plan_reasoning_jobs import completion_request, verified_completion

        request = completion_request(self.jobs, job_id, plan_id)
        verified_completion(self.jobs, request)
        return dict(self.jobs.submit("plan", request))

    def prepare_plan(self, job_id: str) -> dict[str, Any]:
        from gamingcreator.ui.plan_reasoning_jobs import original_snapshot

        snapshot, original = original_snapshot(self.jobs, job_id)
        snapshot = with_knowledge(
            snapshot,
            planning_knowledge(
                KnowledgeStore(self.jobs.repository).entries(),
                snapshot.brief.game,
                snapshot.brief.mandatory_topics,
                snapshot.brief.objective,
            ),
        )
        eligible = with_topics(snapshot, mapping_version="plan-topics-v2")
        snapshot = fit_plan_context(eligible)
        result = self._prepare(snapshot, original["projectId"], job_id, "", "", "plan")
        result["candidateCoverage"] = plan_candidate_coverage(eligible, snapshot)
        result["knowledge"] = snapshot.payload.get("knowledge", [])
        if window := snapshot.payload.get("candidateWindow"):
            result["payloadSummary"]["eligibleCandidateCount"] = window["eligibleCount"]
        result["originalRequest"] = {
            key: original[key]
            for key in ("brief", "fps", "runIds", "eventIds", "clipRanges")
            if key in original
        }
        return result

    def prepare_copy(self, render_job_id: str) -> dict[str, Any]:
        """Stage B: AI title/description/tags for a finished video (2026-11-11)."""
        from gamingcreator.ui.publication_jobs import copy_inputs

        project_id, brief, segments, fps = copy_inputs(self.jobs, render_job_id)
        snapshot = copy_snapshot(render_job_id, brief, segments, fps)
        return self._prepare(snapshot, project_id, render_job_id, "", "", "copy")

    def _narration_snapshot(
        self, job_id: str, plan_id: str, knowledge: list[dict[str, Any]] | None = None
    ) -> tuple[NarrationSnapshot, str]:
        chain = load_chain(self.jobs, job_id, plan_id)
        brief = CreativeBrief.from_json(chain.report["brief"])
        if knowledge is None:
            entries = planning_knowledge(
                KnowledgeStore(self.jobs.repository).entries(),
                brief.game,
                brief.mandatory_topics,
                brief.objective,
            )
            knowledge = [
                {
                    "entryId": entry["entryId"],
                    "text": entry["text"],
                    "citation": " · ".join(
                        str(part)
                        for part in (
                            entry["title"],
                            entry["source"].get("label", ""),
                            entry["entryId"],
                        )
                        if part
                    ),
                }
                for entry in entries
            ]
        snapshot = narration_snapshot(
            job_id,
            plan_id,
            chain.digest,
            chain.root_sha,
            brief,
            version_clips(chain.edl, chain.root_sha),
            chain.plan.frames,
            chain.plan.fps,
            knowledge,
        )
        return snapshot, chain.project_id

    def prepare_narration(self, job_id: str, plan_id: str) -> dict[str, Any]:
        snapshot, project_id = self._narration_snapshot(job_id, plan_id)
        return self._prepare(snapshot, project_id, job_id, plan_id, "", "narration")

    def prepare_direction(
        self, project: str, work: str, payload: Any, *, effects: bool = False
    ) -> dict[str, Any]:
        self.jobs.project(project)
        CreationWorkStore(self.jobs.safe(self.jobs.root / "works")).read(work, project)
        knowledge = []
        if not effects and isinstance(payload, dict):
            payload = dict(payload)
            game = payload.pop("game", "")
            if "knowledge" in payload or not isinstance(game, str):
                raise ValueError("请选择本机游戏资料库。")
            if game.strip():
                query = str(payload.get("instruction", "")) + " " + str(payload.get("script", ""))
                if not payload.get("script"):
                    query += " ".join(str(t) for t in payload.get("lockedLines", []))
                knowledge = director_knowledge(
                    KnowledgeStore(self.jobs.repository).entries(), game.strip(), query
                )
                if knowledge:
                    payload["knowledge"] = knowledge
        result = self._prepare(
            Effects.create(payload) if effects else Direction.create(payload),
            project,
            "work:" + work,
            "",
            "",
            "effects" if effects else "direction",
        )
        if knowledge:
            result["knowledge"] = knowledge
        return result

    def prepare_brief(
        self, sentence: object, games: object, project_id: object = None, work_id: object = None
    ) -> dict[str, Any]:
        """Bind an explicit work, or retain the conservative legacy unassigned budget."""
        snapshot = brief_snapshot(sentence, games, prompt_version=BRIEF_PROMPT_VERSION_V3)
        if project_id is not None or work_id is not None:
            if not isinstance(project_id, str) or not isinstance(work_id, str):
                raise ValueError("项目与作品身份必须同时提供。")
            self.jobs.project(project_id)
            CreationWorkStore(self.jobs.safe(self.jobs.root / "works")).read(work_id, project_id)
            return self._prepare(snapshot, project_id, "work:" + work_id, "", "", "brief")
        return self._prepare(snapshot, "", "brief-unassigned", "", "", "brief")

    def _prepare(
        self,
        snapshot: Snapshot,
        project_id: str,
        job_id: str,
        plan_id: str,
        instruction: str,
        purpose: str = "edit",
    ) -> dict[str, Any]:
        request = _request_for(snapshot, instruction)
        validate_reasoning_text(request)
        output_tokens = (
            8192
            if request.schema_version
            in (
                "direction-v1",
                "plan-proposal-v3",
                "plan-proposal-v4",
                "narration-understanding-v1",
            )
            else 2048
        )
        quote = self.price.reservation_cny(self.price.context_limit_tokens, output_tokens)
        if quote <= 0 or MODEL.casefold() not in {s.casefold() for s in self.price.model_aliases}:
            raise ValueError("Unknown or invalid pilot cost upper bound.")
        record = {
            "schemaVersion": PREPARED_SCHEMA,
            "purpose": purpose,
            "intentId": uuid4().hex,
            "jobId": job_id,
            "planId": plan_id,
            "projectId": project_id,
            "snapshotFingerprint": snapshot.fingerprint,
            "instruction": instruction,
            "request": asdict(request),
            "requestHash": _digest(asdict(request)),
            "requestedModel": MODEL,
            "maxOutputTokens": output_tokens,
            "maxCostCny": str(quote),
            "priceVersion": self.price.version,
            "priceHash": _digest(_jsonable(asdict(self.price))),
        }
        if request.prompt_version == SCOPED_REPLACEMENT_PROMPT:
            record["targetClipId"] = snapshot.payload["scopedReplacementClipId"]
        budget_key = self._scope_key(job_id, project_id)
        if budget_key is not None:
            record["budgetKey"] = budget_key
        prepared_hash = _digest(record)
        directory = self._directory(prepared_hash)
        _write(directory, "prepared.json", record)
        return {
            "budget": self._budget_decision(record).as_dict(),
            "purpose": purpose,
            "preparedHash": prepared_hash,
            "snapshotFingerprint": snapshot.fingerprint,
            "requestedModel": MODEL,
            "maxOutputTokens": output_tokens,
            "maxCostCny": str(quote),
            "priceVersion": self.price.version,
            "promptVersion": request.prompt_version,
            "schemaVersion": request.schema_version,
            "requestHash": record["requestHash"],
            "payloadPreview": {"system": request.system, "user": request.user},
            "payloadSummary": {
                "textOnly": True,
                "inputFrames": 0,
                "clipCount": len(snapshot.clips)
                if isinstance(snapshot, PlanSnapshot)
                else len(snapshot.payload["clips"])
                if isinstance(snapshot, NarrationSnapshot)
                else len(snapshot.payload["shots"])
                if isinstance(snapshot, CopySnapshot)
                else 0
                if isinstance(snapshot, (BriefSnapshot, Direction, Effects))
                else len(snapshot.payload["parent_edl"]["segments"]),
            },
        }

    def _prepared(self, prepared_hash: str) -> dict[str, Any]:
        record = _read(self._directory(prepared_hash), "prepared.json", PREPARED_SCHEMA)
        if _digest(record) != prepared_hash:
            raise ValueError("Prepared parameters changed.")
        return record

    def _current(self, record: dict[str, Any]) -> Snapshot:
        if record.get("purpose") in ("replacement", "insertion", "mixed"):
            if record["purpose"] == "insertion":
                snapshot, project = self._insertion_snapshot(
                    record["jobId"],
                    record["planId"],
                    restrict_anchors=record["request"]["prompt_version"]
                    == "creation-insertion-prompt-v2",
                )
            elif record["purpose"] == "mixed":
                replacement, project = self._replacement_snapshot(record["jobId"], record["planId"])
                version = {
                    MIXED_ACTIONS_PROMPT: MIXED_ACTIONS_SCHEMA,
                    MIXED_ACTIONS_PROMPT_V3: MIXED_ACTIONS_SCHEMA_V3,
                    MIXED_ACTIONS_PROMPT_V4: MIXED_ACTIONS_SCHEMA_V4,
                }.get(record["request"]["prompt_version"])
                snapshot = (
                    actions_snapshot(replacement, version=version)
                    if version
                    else mixed_snapshot(replacement)
                )
            else:
                prompt = record["request"]["prompt_version"]
                snapshot, project = self._replacement_snapshot(
                    record["jobId"],
                    record["planId"],
                    multi=prompt
                    in ("creation-replacement-prompt-v2", "creation-replacement-prompt-v3"),
                    conflict_hints=prompt == "creation-replacement-prompt-v3",
                    target_clip_id=record["targetClipId"]
                    if prompt == SCOPED_REPLACEMENT_PROMPT
                    else None,
                )
            if (
                project != record["projectId"]
                or snapshot.fingerprint != record["snapshotFingerprint"]
                or _digest(asdict(_request_for(snapshot, record["instruction"])))
                != record["requestHash"]
            ):
                raise ValueError("Saved footage-edit inputs changed; prepare again.")
            return snapshot
        if record.get("purpose") == "narration":
            return self._current_narration(record)
        if record.get("purpose", "edit") == "plan":
            return self._current_plan(record)
        if record.get("purpose") == "copy":
            return self._current_copy(record)
        if record.get("purpose") in ("direction", "effects"):
            factory = Effects if record["purpose"] == "effects" else Direction
            snap = factory.create(json.loads(record["request"]["user"]))
            if (
                snap.fingerprint != record["snapshotFingerprint"]
                or asdict(snap.request()) != record["request"]
            ):
                raise ValueError("剪辑方向输入已变化")
            return snap
        if record.get("purpose") == "brief":
            return self._current_brief(record)
        snapshot, project_id = self._snapshot(
            record["jobId"], record["planId"], _overlay_mode(record)
        )
        if (
            project_id != record["projectId"]
            or snapshot.fingerprint != record["snapshotFingerprint"]
        ):
            raise ValueError("Saved parent changed; prepare again.")
        if (
            _digest(asdict(reasoning_request(snapshot, record["instruction"])))
            != record["requestHash"]
        ):
            raise ValueError("Prepared request changed.")
        return snapshot

    def _current_plan(self, record: dict[str, Any]) -> PlanSnapshot:
        from gamingcreator.ui.plan_reasoning_jobs import original_snapshot

        snapshot, original = original_snapshot(self.jobs, record["jobId"])
        frozen = json.loads(record["request"]["user"])["snapshot"]
        snapshot = with_knowledge(snapshot, frozen.get("knowledge", []))
        if "topicMapping" in frozen:
            snapshot = with_topics(
                snapshot, mapping_version=frozen["topicMapping"]["schemaVersion"]
            )
        if "candidateWindow" in frozen:
            snapshot = replay_plan_window(snapshot, frozen)
        request = plan_reasoning_request(
            snapshot, prompt_version=record["request"]["prompt_version"]
        )
        if (
            original["projectId"] != record["projectId"]
            or snapshot.fingerprint != record["snapshotFingerprint"]
            or _digest(asdict(request)) != record["requestHash"]
        ):
            raise ValueError("Saved planning inputs changed; prepare again.")
        return snapshot

    def _current_copy(self, record: dict[str, Any]) -> CopySnapshot:
        from gamingcreator.ui.publication_jobs import copy_inputs

        project_id, brief, segments, fps = copy_inputs(self.jobs, record["jobId"])
        snapshot = copy_snapshot(record["jobId"], brief, segments, fps)
        if (
            project_id != record["projectId"]
            or snapshot.fingerprint != record["snapshotFingerprint"]
            or _digest(asdict(copy_request(snapshot))) != record["requestHash"]
        ):
            raise ValueError("The video changed; prepare again.")
        return snapshot

    def _current_narration(self, record: dict[str, Any]) -> NarrationSnapshot:
        frozen = json.loads(record["request"]["user"])["snapshot"]
        snapshot, project_id = self._narration_snapshot(
            record["jobId"], record["planId"], frozen["knowledge"]
        )
        if (
            project_id != record["projectId"]
            or snapshot.fingerprint != record["snapshotFingerprint"]
            or _digest(asdict(narration_request(snapshot, record["request"]["prompt_version"])))
            != record["requestHash"]
        ):
            raise ValueError("Saved narration inputs changed; prepare again.")
        return snapshot

    def _current_brief(self, record: dict[str, Any]) -> BriefSnapshot:
        # The sentence is the whole input: rebuild it from the frozen request and re-bind.
        frozen = json.loads(record["request"]["user"])["snapshot"]
        snapshot = brief_snapshot(
            frozen.get("sentence"),
            frozen.get("knownGames"),
            prompt_version=record["request"]["prompt_version"],
        )
        request = asdict(brief_request(snapshot))
        if (
            snapshot.fingerprint != record["snapshotFingerprint"]
            or request != record["request"]
            or _digest(request) != record["requestHash"]
        ):
            raise ValueError("Prepared brief changed; prepare again.")
        return snapshot

    def adopt_plan(self, prepared_hash: str) -> dict[str, Any]:
        from gamingcreator.ui.plan_reasoning_jobs import adopt

        return adopt(self, prepared_hash)

    def read_result(self, prepared_hash: str) -> dict[str, Any]:
        self._prepared(prepared_hash)
        result = _read(
            self.jobs.safe(self._directory(prepared_hash) / "attempt/result"),
            "result.json",
            RESULT_SCHEMA,
        )
        if result.get("preparedHash") != prepared_hash:
            raise ValueError("Result belongs to another preparation.")
        if "providerOutputSha256" in result:
            reference = result["providerOutputSha256"]
            if not isinstance(reference, str) or not re.fullmatch("[a-f0-9]{64}", reference):
                raise ValueError("Invalid provider output reference.")
            self.read_provider_output(prepared_hash, reference)
        return result

    def read_provider_output(
        self, prepared_hash: str, expected_sha256: str | None = None
    ) -> dict[str, Any]:
        """Read local evidence, including an interrupted attempt; never apply or resend it."""
        self._prepared(prepared_hash)
        directory = self.jobs.safe(self._directory(prepared_hash) / "attempt/provider-output")
        document = _read(directory, "output.json", OUTPUT_SCHEMA, expected_sha256=expected_sha256)
        if document.get("preparedHash") != prepared_hash:
            raise ValueError("Provider output identity or result reference mismatch.")
        return document

    def _retain_output(self, attempt: Path, prepared_hash: str, output: Any) -> str:
        directory = self.jobs.safe(attempt / "provider-output")
        _write(
            directory,
            "output.json",
            {"schemaVersion": OUTPUT_SCHEMA, "preparedHash": prepared_hash, "output": output},
        )
        self.read_provider_output(prepared_hash)
        return sha256(read_bounded(directory / "output.json")).hexdigest()

    async def execute(
        self,
        prepared_hash: str,
        expected_snapshot_fingerprint: str,
        confirmed_max_cny: Decimal,
    ) -> dict[str, Any]:
        record = self._prepared(prepared_hash)
        if (
            expected_snapshot_fingerprint != record["snapshotFingerprint"]
            or not isinstance(confirmed_max_cny, Decimal)
            or not confirmed_max_cny.is_finite()
            or confirmed_max_cny < Decimal(record["maxCostCny"])
        ):
            raise ValueError(
                "Explicit matching snapshot and sufficient amount confirmation required."
            )
        return await self._execute(prepared_hash, record, confirmed_max_cny, budget=False)

    async def execute_within_budget(
        self, prepared_hash: str, expected_snapshot_fingerprint: str
    ) -> dict[str, Any]:
        """Send without a per-call confirmation while the user's monthly AI budget allows it
        (2026-11-11 authorization); the confirmation file records the policy instead."""
        record = self._prepared(prepared_hash)
        if expected_snapshot_fingerprint != record["snapshotFingerprint"]:
            raise ValueError("Snapshot changed; prepare again.")
        return await self._execute(
            prepared_hash, record, Decimal(record["maxCostCny"]), budget=True
        )

    async def _execute(
        self,
        prepared_hash: str,
        record: dict[str, Any],
        confirmed_max_cny: Decimal,
        *,
        budget: bool,
    ) -> dict[str, Any]:
        directory = self._directory(prepared_hash)
        lock = ProjectWriterLock(directory)
        lock.acquire()
        try:
            attempt = self.jobs.safe(directory / "attempt")
            if attempt.exists():
                if self.jobs.safe(attempt / "result").exists():
                    result = self.read_result(prepared_hash)
                    if result["status"] == "completed":
                        return result
                raise ValueError("Attempt already consumed; prepare and confirm a new intent.")
            validate_reasoning_text(ReasoningRequest(**record["request"]))
            snapshot = await asyncio.to_thread(self._current, record)
            current_key = self._scope_key(record["jobId"], record["projectId"])
            if "budgetKey" in record and current_key != record["budgetKey"]:
                raise ValueError("作品预算来源已变更。")
            if record["priceHash"] != _digest(_jsonable(asdict(self.price))):
                raise ValueError("Price snapshot changed; prepare again.")
            confirmation: dict[str, Any] = {
                "schemaVersion": CONFIRMATION_SCHEMA,
                "preparedHash": prepared_hash,
                "expectedSnapshotFingerprint": record["snapshotFingerprint"],
                "confirmedMaxCny": str(confirmed_max_cny),
                "confirmationSource": "execute-api-parameters",
            }
            if budget:
                self._confirm_within_budget(record, attempt, confirmation)
            else:
                _write(attempt / "planned", "confirmation.json", confirmation)
            return await self._run(record, prepared_hash, snapshot, attempt, confirmed_max_cny)
        finally:
            lock.close()

    def _confirm_within_budget(
        self, record: dict[str, Any], attempt: Path, confirmation: dict[str, Any]
    ) -> None:
        # One budget writer at a time: the check and the reservation it records are atomic.
        budget_lock = ProjectWriterLock(self.root)
        budget_lock.acquire()
        try:
            decision = self._budget_decision(record)
            if not decision.allowed:
                raise ValueError(f"{decision.reason}，需要你单独确认这次调用。")
            confirmation.update(
                confirmationSource=BUDGET_SOURCE,
                policyId=ai_budget.POLICY_ID,
                policyText=ai_budget.POLICY_TEXT,
                budgetCeilingCny=str(decision.ceiling_cny),
                monthSpentCny=str(decision.month_spent_cny),
                videoSpentCny=str(decision.video_spent_cny),
                confirmedAt=datetime.now().astimezone().isoformat(),
            )
            _write(attempt / "planned", "confirmation.json", confirmation)
        finally:
            budget_lock.close()

    def _budget_decision(self, record: dict[str, Any]) -> ai_budget.BudgetDecision:
        request = record["request"]
        ceiling = ai_budget.call_ceiling_cny(
            self.price, request["system"] + request["user"], record["maxOutputTokens"]
        )
        month = datetime.now().astimezone().strftime("%Y-%m")
        key = self._record_key(record)
        return ai_budget.decide(self._spends(), key, month, ceiling)

    def _scope_key(self, job_id: str, project_id: str) -> str | None:
        if job_id.startswith("brief-"):
            return None
        # Old snapshot-only fixtures have non-job IDs and no persisted request at all.
        if not re.fullmatch("[a-f0-9]{32}", job_id) and not job_id.startswith("work:"):
            if not (self.jobs.jobs / job_id / "request.json").exists():
                return None
        return resolve_budget_key(self.jobs, job_id, project_id, self._prepared)

    def _record_key(self, record: dict[str, Any]) -> str:
        if "budgetKey" in record:
            return str(record["budgetKey"])
        return self._scope_key(record["jobId"], record["projectId"]) or str(record["jobId"])

    def _spend_key(self, record: dict[str, Any]) -> str:
        try:
            return self._record_key(record)
        except (AppError, ValueError, KeyError, TypeError, OSError):
            return "?"

    def _spends(self) -> list[ai_budget.Spend]:
        """Every confirmed attempt, charged at its known cost, else its recorded ceiling, else
        its full reservation; an unreadable attempt is charged the full-context reservation."""
        rows = []
        for directory in self.root.iterdir():
            planned = directory / "attempt" / "planned" / "confirmation.json"
            if not re.fullmatch("[a-f0-9]{64}", directory.name) or not planned.is_file():
                continue
            month = datetime.fromtimestamp(planned.stat().st_mtime).astimezone().strftime("%Y-%m")
            job, cny = "?", self.price.reservation_cny(self.price.context_limit_tokens, 8192)
            try:
                record = self._prepared(directory.name)
                job = self._spend_key(record)
                cny = Decimal(record["maxCostCny"])
                confirmation = _read(planned.parent, "confirmation.json", CONFIRMATION_SCHEMA)
                month = str(confirmation.get("confirmedAt", month))[:7]
                cny = Decimal(confirmation.get("budgetCeilingCny", cny))
                if (directory / "attempt" / "result").exists():
                    billing = self.read_result(directory.name).get("billing") or {}
                    if billing.get("knownCostCny") is not None:
                        cny = Decimal(billing["knownCostCny"])
            except (ValueError, KeyError, TypeError, OSError, ArithmeticError):
                pass
            rows.append(ai_budget.Spend(month, job, cny))
        return rows

    async def _run(
        self,
        record: dict[str, Any],
        prepared_hash: str,
        snapshot: Snapshot,
        attempt: Path,
        confirmed_max_cny: Decimal,
    ) -> dict[str, Any]:
        request = ReasoningRequest(**record["request"])

        async def gate(candidate: ReasoningRequest) -> bool:
            confirmed = _read(attempt / "planned", "confirmation.json", CONFIRMATION_SCHEMA)
            return (
                confirmed["preparedHash"] == prepared_hash
                and confirmed["expectedSnapshotFingerprint"] == snapshot.fingerprint
                and Decimal(confirmed["confirmedMaxCny"]) >= Decimal(record["maxCostCny"])
                and _digest(asdict(candidate)) == record["requestHash"]
            )

        ledger = BudgetLedger(confirmed_max_cny, 1, 1)
        provider = DeepSeekCreationReasoningProvider(
            approval=gate,
            ledger=ledger,
            recorder=_Recorder(attempt),
            reservation_cny=Decimal(record["maxCostCny"]),
            price_snapshot=self.price,
            transport=self.transport,
            max_output_tokens=record["maxOutputTokens"],
        )
        result: dict[str, Any] = {
            "schemaVersion": RESULT_SCHEMA,
            "purpose": record.get("purpose", "edit"),
            "preparedHash": prepared_hash,
            "status": "failed",
            "proposal": None,
            "metadata": None,
        }
        stage = "provider"
        try:
            response = await provider.complete(
                request, CancellationContext(prepared_hash, self.timeout_seconds)
            )
            result.update(
                status=response.status.value,
                metadata=_jsonable(asdict(response.metadata)),
                errorCode=None if response.error is None else response.error.code,
            )
            if response.status == ProviderStatus.COMPLETED:
                stage = "persist_output"
                result["providerOutputSha256"] = self._retain_output(
                    attempt, prepared_hash, response.output
                )
                result.update(_validated_output(snapshot, response.output))
                if (
                    request.schema_version in ORDERED_ACTION_SCHEMAS
                    and isinstance(snapshot, EditingSnapshot)
                    and result.get("mixed", {}).get("kind") == "mixed_edit"
                ):
                    stage = "validate_timeline"
                    await asyncio.to_thread(
                        self._combined_editor,
                        snapshot,
                        result,
                        snapshot.payload["parentReceiptSha256"],
                        layout_only=True,
                    )
        except asyncio.CancelledError:
            result.update(status="cancelled", errorCode="reasoning.cancelled")
        except _OutputValidationError as error:
            result.update(status="failed", errorCode="reasoning.failed", failureStage=error.stage)
        except Exception:
            result.update(status="failed", errorCode="reasoning.failed", failureStage=stage)
        result["billing"] = {
            "reservedCny": str(ledger.reserved_cny),
            "knownCostCny": None if ledger.unresolved_attempts else str(ledger.known_cost_cny),
            "unresolvedAttempts": ledger.unresolved_attempts,
        }
        _write(self.jobs.safe(attempt / "result"), "result.json", result)
        return result

    def revision_for_application(self, prepared_hash: str) -> dict[str, Any]:
        record = self._prepared(prepared_hash)
        if record.get("purpose", "edit") != "edit":
            raise ValueError("Plan results cannot edit a timeline.")
        result = self.read_result(prepared_hash)
        proposal = _stored_edit(result)
        current = self._current(record)
        assert isinstance(current, EditingSnapshot)
        chain = load_chain(self.jobs, record["jobId"], record["planId"])
        verified = _editing_snapshot(chain, record["jobId"], _overlay_mode(record))
        if verified.fingerprint != current.fingerprint:
            raise ValueError("Saved parent changed before application.")
        revised = self._build_edit_revision(proposal, current, chain)
        _proposal_overlays(self.jobs, chain, current, json.loads(proposal.response_json), revised)
        return revised

    def _build_edit_revision(
        self,
        proposal: CreationProposal,
        current: EditingSnapshot,
        chain: Any,
        *,
        defer_timing: bool = False,
    ) -> dict[str, Any]:
        revised = revision_for_application(
            proposal,
            current,
            candidate_manifest=chain.manifest,
            defer_inherited_overlay_timing=defer_timing,
        )
        if chain.edl.get("schemaVersion") in (
            "edit-decision-revision-v4",
            "edit-decision-revision-v5",
        ):
            if chain.manifest is None:
                raise ValueError("A v4 parent requires its verified candidate manifest.")
            revised, _ = prepare_revision(
                self.jobs,
                {
                    "clips": clip_rows(current)
                    if proposal.response["kind"] == "overlay_edit_proposal"
                    else proposal.response["clips"],
                    "replacements": [],
                    **(
                        {"insertions": []}
                        if chain.edl.get("schemaVersion") == "edit-decision-revision-v5"
                        else {}
                    ),
                    "candidateManifestSha256": candidate_manifest_sha(chain.manifest),
                },
                chain,
            )
        return revised

    def _editor_result(
        self, prepared_hash: str, current: EditingSnapshot, follow: frozenset[str]
    ) -> dict[str, Any]:
        result = self.read_result(prepared_hash)
        reference = result.get("providerOutputSha256")
        stage = result.get("failureStage")
        eligible = (stage == "validate_timeline" and result.get("purpose") == "mixed") or (
            stage == "validate_proposal"
            and "overlays" in follow
            and "overlaySnapshotVersion" in current.payload
        )
        if follow and result["status"] == "failed" and reference and eligible:
            # Derive a read-only projection from retained, hash-checked evidence. A
            # failed receipt remains failed and cannot enter the paid execution path.
            output = self.read_provider_output(prepared_hash, reference)["output"]
            result = {**result, **_validated_output(current, output), "status": "completed"}
        return result

    def _replacement_for_editor(
        self,
        record: dict[str, Any],
        prepared_hash: str,
        job_id: str,
        plan_id: str,
        expected_parent: str,
        follow: frozenset[str],
    ) -> dict[str, Any]:
        from gamingcreator.ui.creation_draft_restore import project_clips, project_timing
        from gamingcreator.ui.replacement_jobs import manifest_for_chain

        if record["jobId"] != job_id or record["planId"] != plan_id:
            raise ValueError("Replacement editor identity changed.")
        current = self._current(record)
        assert isinstance(current, EditingSnapshot)
        if current.payload["parentReceiptSha256"] != expected_parent:
            raise ValueError("Replacement parent changed.")
        scoped = "scopedReplacementClipId" in current.payload
        if scoped:
            follow = frozenset()
        result = self._editor_result(prepared_hash, current, follow)
        if current.payload.get("mixedSnapshotVersion") in ACTION_SCHEMAS:
            return self._combined_editor(current, result, expected_parent, follow=follow)
        proposal, operations = _footage_operations(current, result)
        chain = load_chain(self.jobs, job_id, plan_id)
        manifest, _ = manifest_for_chain(self.jobs, chain)
        rows, replacements = _replacement_rows(chain, manifest, operations)
        if proposal is not None:
            rows = mixed_followup(current, rows, proposal["edit"])
            target = replacements[0]["targetClipId"]
            index = next(i for i, row in enumerate(rows) if row["clipId"] == target)
            for row in rows[index : index + 2]:
                row["transitionIn"] = {"type": "cut", "frames": 0}
        request = {
            "parentJobId": job_id,
            "clips": rows,
            "replacements": replacements,
            "candidateManifestSha256": candidate_manifest_sha(manifest),
            **(
                {"insertions": []}
                if chain.edl.get("schemaVersion") == "edit-decision-revision-v5"
                else {}
            ),
        }
        revised, _ = prepare_revision(self.jobs, request, chain)
        if scoped:
            clocks = ("outputStartFrame", "outputFrames")
            if [tuple(row[k] for k in clocks) for row in revised["segments"]] != [
                tuple(row[k] for k in clocks) for row in chain.edl["segments"]
            ]:
                raise ValueError("Scoped replacement would change the saved timing.")
        projection = project_clips(self.jobs, request, chain, manifest)
        for clip in projection["clips"]:
            if (
                clip["clipId"] in {r["targetClipId"] for r in replacements}
                and "rangeProvenance" not in clip
            ):
                clip["rangeProvenance"] = None
        return {
            **projection,
            "preparedHash": prepared_hash,
            "jobId": job_id,
            "planId": plan_id,
            "expectedParentReceiptSha256": expected_parent,
            **project_timing(self.jobs, chain, revised, {}, follow),
        }

    def _combined_editor(
        self,
        snapshot: EditingSnapshot,
        result: dict[str, Any],
        parent_sha: str,
        *,
        follow: frozenset[str] = frozenset(),
        layout_only: bool = False,
    ) -> dict[str, Any]:
        from gamingcreator.ui.creation_draft_restore import preview as preview_draft
        from gamingcreator.ui.replacement_jobs import manifest_for_chain

        proposal = result.get("mixed")
        if result["status"] != "completed" or not proposal or proposal["kind"] != "mixed_edit":
            raise ValueError("No usable combined proposal.")
        job_id, plan_id = snapshot.payload["jobId"], snapshot.payload["planId"]
        chain = load_chain(self.jobs, job_id, plan_id, read_only=True)
        manifest, _ = manifest_for_chain(self.jobs, chain)
        operations = action_operations(snapshot, validate_actions(snapshot, proposal))
        swaps: list[dict[str, Any]] = []
        rows = clip_rows(snapshot)
        if operations.replacements:
            rows, swaps = _replacement_rows(chain, manifest, operations.replacements)
        rows = edit_original_rows(snapshot, rows, operations.original_edits)
        insertions = [
            _insert_combined_row(rows, manifest, parent_sha, operation)
            for operation in reversed(operations.insertions)
        ]
        insertions.reverse()
        swapped = {item["targetClipId"] for item in swaps}
        previous = None
        for row in rows:
            identity = row["clipId"]
            if identity in swapped or previous in swapped:
                row["transitionIn"] = {"type": "cut", "frames": 0}
            previous = identity

        preserved = {r["clipId"] for r in rows} - swapped
        request = {
            "projectId": chain.project_id,
            "parentJobId": job_id,
            "planId": plan_id,
            "expectedParentReceiptSha256": parent_sha,
            "clips": rows,
            "subtitleOverrides": [
                row for row in chain.subtitle_overrides if row["clipId"] in preserved
            ],
            "audioMix": chain.audio_mix.to_json(),
            "narration": chain.narration.to_json() if chain.narration is not None else None,
            "overlays": chain.overlays.to_json(),
            "replacements": swaps,
            "candidateManifestSha256": candidate_manifest_sha(manifest),
        }
        if insertions or chain.edl.get("schemaVersion") == "edit-decision-revision-v5":
            request["insertions"] = insertions
        projection = preview_draft(self.jobs, request, follow_shots=follow, layout_only=layout_only)
        for row in projection["clips"]:
            if row["clipId"] in swapped:
                row.setdefault("rangeProvenance", None)
        return {
            **projection,
            "preparedHash": result["preparedHash"],
            "jobId": job_id,
            "planId": plan_id,
            "expectedParentReceiptSha256": parent_sha,
        }

    def _insertion_for_editor(
        self,
        record: dict[str, Any],
        prepared_hash: str,
        job_id: str,
        plan_id: str,
        expected_parent: str,
        follow: frozenset[str],
    ) -> dict[str, Any]:
        from gamingcreator.application.creation_insertions import insertion_id
        from gamingcreator.application.creation_replacement_proposals import insertion_operation
        from gamingcreator.ui.creation_draft_restore import project_clips, project_timing
        from gamingcreator.ui.replacement_jobs import manifest_for_chain

        if record["jobId"] != job_id or record["planId"] != plan_id:
            raise ValueError("Insertion editor identity changed.")
        current = self._current(record)
        assert isinstance(current, EditingSnapshot)
        if current.payload["parentReceiptSha256"] != expected_parent:
            raise ValueError("Insertion parent changed.")
        result = self.read_result(prepared_hash)
        if (
            result["status"] != "completed"
            or result.get("insertion", {}).get("kind") != "insertion"
        ):
            raise ValueError("No usable insertion proposal.")
        operation = insertion_operation(current, result["insertion"])
        chain = load_chain(self.jobs, job_id, plan_id, read_only=True)
        manifest, _ = manifest_for_chain(self.jobs, chain)
        candidate = next(
            c for c in manifest["candidates"] if c["candidateId"] == operation["candidateId"]
        )
        rows = operation["rows"]
        insertion = {
            "afterClipId": rows[operation["index"]]["clipId"],
            "candidateId": candidate["candidateId"],
            "startUs": candidate["startUs"],
            "endUs": candidate["startUs"] + operation["durationUs"],
        }
        insertion["newClipId"] = insertion_id(expected_parent, insertion)
        rows.insert(
            operation["index"] + 1,
            {
                "clipId": insertion["newClipId"],
                "startUs": insertion["startUs"],
                "endUs": insertion["endUs"],
                "speed": {"numerator": 1, "denominator": 1},
                "transitionIn": {"type": "cut", "frames": 0},
            },
        )
        request = {
            "parentJobId": job_id,
            "clips": rows,
            "replacements": [],
            "insertions": [insertion],
            "candidateManifestSha256": candidate_manifest_sha(manifest),
        }
        revised, _ = prepare_revision(self.jobs, request, chain)
        return {
            **project_clips(self.jobs, request, chain, manifest),
            "preparedHash": prepared_hash,
            "jobId": job_id,
            "planId": plan_id,
            "expectedParentReceiptSha256": expected_parent,
            **project_timing(self.jobs, chain, revised, {}, follow),
        }

    def proposal_for_editor(
        self,
        prepared_hash: str,
        job_id: str,
        plan_id: str,
        expected_parent_receipt_sha256: str,
        *,
        follow: frozenset[str] = frozenset(),
    ) -> dict[str, Any]:
        from gamingcreator.ui.creation_draft_restore import project_timing

        record = self._prepared(prepared_hash)
        if record.get("purpose") == "insertion":
            return self._insertion_for_editor(
                record, prepared_hash, job_id, plan_id, expected_parent_receipt_sha256, follow
            )
        if record.get("purpose") in ("replacement", "mixed"):
            return self._replacement_for_editor(
                record, prepared_hash, job_id, plan_id, expected_parent_receipt_sha256, follow
            )
        if record["jobId"] != job_id or record["planId"] != plan_id:
            raise ValueError("Prepared job or plan does not match the editor.")
        if record.get("purpose", "edit") != "edit":
            raise ValueError("Plan results cannot edit a timeline.")
        current = self._current(record)
        assert isinstance(current, EditingSnapshot)
        if current.payload["parentReceiptSha256"] != expected_parent_receipt_sha256:
            raise ValueError("Saved parent changed; prepare again.")
        chain = load_chain(self.jobs, job_id, plan_id, read_only=True)
        verified = _editing_snapshot(chain, job_id, _overlay_mode(record))
        if verified.fingerprint != current.fingerprint:
            raise ValueError("Saved parent changed before editor preview.")
        saved = self._editor_result(prepared_hash, current, follow)
        proposal = _stored_edit(saved)
        revised = self._build_edit_revision(proposal, current, chain, defer_timing=True)
        response = saved["proposal"]["response"]
        overlay_only = response["kind"] == "overlay_edit_proposal"
        request = (
            {"overlays": overlay_selection(current, response).to_json()} if overlay_only else {}
        )
        snapshot = create_snapshot(
            job_id,
            plan_id,
            expected_parent_receipt_sha256,
            current.payload["rootReceiptSha256"],
            revised,
        )
        timing = project_timing(
            self.jobs, chain, revised, request, frozenset() if overlay_only else follow
        )
        return {
            **timing,
            "clips": clip_rows(snapshot),
            **(
                {"insertions": []}
                if revised.get("schemaVersion") == "edit-decision-revision-v5"
                else {}
            ),
            "preparedHash": prepared_hash,
            "jobId": job_id,
            "planId": plan_id,
            "expectedParentReceiptSha256": expected_parent_receipt_sha256,
        }


def _request_for(snapshot: Snapshot, instruction: str) -> ReasoningRequest:
    if isinstance(snapshot, EditingSnapshot) and "mixedSnapshotVersion" in snapshot.payload:
        return (
            actions_request(snapshot, instruction)
            if snapshot.payload["mixedSnapshotVersion"] in ACTION_SCHEMAS
            else mixed_request(snapshot, instruction)
        )
    if isinstance(snapshot, EditingSnapshot) and "insertionSnapshotVersion" in snapshot.payload:
        from gamingcreator.application.creation_replacement_proposals import insertion_request

        return insertion_request(snapshot, instruction)
    if isinstance(snapshot, EditingSnapshot) and "replacementSnapshotVersion" in snapshot.payload:
        from gamingcreator.application.creation_replacement_proposals import replacement_request

        if snapshot.payload["replacementSnapshotVersion"] == "creation-replacement-v2":
            from gamingcreator.application.creation_replacement_proposals import (
                multi_replacement_request,
            )

            return multi_replacement_request(snapshot, instruction)
        return replacement_request(snapshot, instruction)
    if isinstance(snapshot, NarrationSnapshot):
        return narration_request(snapshot)
    if isinstance(snapshot, PlanSnapshot):
        return plan_reasoning_request(snapshot)
    if isinstance(snapshot, CopySnapshot):
        return copy_request(snapshot)
    if isinstance(snapshot, (Direction, Effects)):
        return snapshot.request()
    if isinstance(snapshot, BriefSnapshot):
        return brief_request(snapshot)
    return reasoning_request(snapshot, instruction)


def _stored_edit(result: dict[str, Any]) -> CreationProposal:
    if result["status"] != "completed" or result["proposal"] is None:
        raise ValueError("No successful edit proposal is available.")
    saved = dict(result["proposal"])
    saved.pop("response")
    saved["changes"] = tuple(saved["changes"])
    return CreationProposal(**saved)


def _validated_output(snapshot: Snapshot, output: Any) -> dict[str, Any]:
    try:
        if isinstance(snapshot, EditingSnapshot) and "mixedSnapshotVersion" in snapshot.payload:
            proposal = (
                validate_actions(snapshot, output)
                if snapshot.payload["mixedSnapshotVersion"] in ACTION_SCHEMAS
                else validate_mixed(snapshot, output)
            )
            return {"purpose": "mixed", "mixed": proposal}
        if isinstance(snapshot, EditingSnapshot) and "insertionSnapshotVersion" in snapshot.payload:
            from gamingcreator.application.creation_replacement_proposals import validate_insertion

            return {"purpose": "insertion", "insertion": validate_insertion(snapshot, output)}
        if (
            isinstance(snapshot, EditingSnapshot)
            and "replacementSnapshotVersion" in snapshot.payload
        ):
            from gamingcreator.application.creation_replacement_proposals import (
                validate_replacement,
            )

            if snapshot.payload["replacementSnapshotVersion"] == "creation-replacement-v2":
                from gamingcreator.application.creation_replacement_proposals import (
                    validate_multi_replacement,
                )

                return {
                    "purpose": "replacement",
                    "replacement": validate_multi_replacement(snapshot, output),
                }
            return {"purpose": "replacement", "replacement": validate_replacement(snapshot, output)}
        if isinstance(snapshot, NarrationSnapshot):
            return {"purpose": "narration", "script": validate_narration(snapshot, output)}
        if isinstance(snapshot, PlanSnapshot):
            return _validated_plan_output(snapshot, output)
        if isinstance(snapshot, CopySnapshot):
            return {"purpose": "copy", "copy": validate_copy(snapshot, output)}
        if isinstance(snapshot, Effects):
            return {"purpose": "effects", **snapshot.validate(output)}
        if isinstance(snapshot, Direction):
            return {"purpose": "direction", "direction": snapshot.validate(output)}
        if isinstance(snapshot, BriefSnapshot):
            return {"purpose": "brief", "brief": validate_brief(snapshot, output)}
        edit = validate_proposal(snapshot, output, defer_inherited_overlay_timing=True)
        return {
            "purpose": "edit",
            "proposal": _jsonable({**asdict(edit), "response": edit.response}),
        }
    except _OutputValidationError:
        raise
    except Exception as error:
        raise _OutputValidationError("validate_proposal") from error


def _validated_plan_output(snapshot: PlanSnapshot, output: Any) -> dict[str, Any]:
    # execute() already bound this attempt to the snapshot (fingerprint + request hash in the
    # send gate). Models mis-copy 64-hex strings (2026-11-09 real send inserted six chars),
    # so the echoed fingerprint is recorded, never trusted, and the bound one is used.
    echo = None
    if isinstance(output, dict) and "snapshotFingerprint" in output:
        echo = "exact" if output["snapshotFingerprint"] == snapshot.fingerprint else "mismatch"
        output = {**output, "snapshotFingerprint": snapshot.fingerprint}
    proposal = validate_plan_proposal(snapshot, output)
    preview = []
    if proposal.response["kind"] == "plan_proposal":
        try:
            report = compile_plan_proposal(snapshot, proposal)
        except Exception as error:
            raise _OutputValidationError("compile_plan") from error
        preview = [
            {
                **plan,
                "segments": [
                    {key: value for key, value in segment.items() if key != "sourcePath"}
                    for segment in plan["segments"]
                ],
            }
            for plan in report["plans"]
        ]
    return {
        "purpose": "plan",
        "proposal": {**asdict(proposal), "response": proposal.response},
        "planPreview": {"fps": snapshot.fps, "plans": preview},
        "fingerprintEcho": echo,
    }


def _insert_combined_row(
    rows: list[dict[str, Any]],
    manifest: dict[str, Any],
    parent_sha: str,
    operation: dict[str, Any],
) -> dict[str, Any]:
    from gamingcreator.application.creation_insertions import insertion_id

    candidate = next(
        c for c in manifest["candidates"] if c["candidateId"] == operation["candidateId"]
    )
    start = candidate["startUs"]
    insertion = {
        "afterClipId": operation["afterClipId"],
        "candidateId": candidate["candidateId"],
        "startUs": start,
        "endUs": start + operation["durationUs"],
        "editMode": "composed-v1",
    }
    insertion["newClipId"] = insertion_id(parent_sha, insertion)
    index = next(i + 1 for i, row in enumerate(rows) if row["clipId"] == operation["afterClipId"])
    rows.insert(
        index,
        {
            "clipId": insertion["newClipId"],
            "startUs": insertion["startUs"],
            "endUs": insertion["endUs"],
            "speed": {"numerator": 1, "denominator": 1},
            "transitionIn": {"type": "cut", "frames": 0},
        },
    )
    return insertion


def _footage_operations(
    snapshot: EditingSnapshot, result: dict[str, Any]
) -> tuple[dict[str, Any] | None, list[dict[str, Any]]]:
    from gamingcreator.application.creation_replacement_proposals import replacement_operations

    if result["status"] == "completed":
        if "mixedSnapshotVersion" in snapshot.payload:
            proposal = validate_mixed(snapshot, result.get("mixed"))
            if proposal["kind"] == "mixed_edit":
                return proposal, mixed_replacement(snapshot, proposal)
        elif result.get("replacement", {}).get("kind") == "replacement":
            return None, replacement_operations(snapshot, result["replacement"])
    raise ValueError("No usable replacement proposal.")


def _replacement_rows(
    chain: Any, manifest: dict[str, Any], operations: list[dict[str, Any]]
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows = operations[0]["rows"]
    parents = version_clips(chain.edl, chain.root_sha)
    candidates = {c["candidateId"]: c for c in manifest["candidates"]}
    replacements = []
    for operation in operations:
        candidate = candidates[operation["candidateId"]]
        row = rows[operation["index"]]
        parent = parents[operation["index"]]
        start = candidate["startUs"]
        end = min(candidate["endUs"], start + row["endUs"] - row["startUs"])
        if (
            parent["sourceSha256"] == candidate["sourceSha256"]
            and row["startUs"] == start
            and row["endUs"] == end
        ):
            raise ValueError("Replacement would leave the source interval unchanged.")
        row.update(startUs=start, endUs=end)
        replacements.append(
            {"targetClipId": row["clipId"], "candidateId": candidate["candidateId"]}
        )
    return rows, replacements
