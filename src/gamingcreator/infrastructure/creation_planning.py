"""Local template planning for CLI and workspace jobs."""

import json
from pathlib import Path

from gamingcreator.application.creation_feedback import CreatorStructureChoice
from gamingcreator.application.creative_planner import candidates, plan_creation, scoring_candidates
from gamingcreator.application.edit_decision import select_edit_decision
from gamingcreator.domain.creation import CreativeBrief
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.creation_files import write_creation
from gamingcreator.infrastructure.ffmpeg_material_scoring import measure_visual_samples
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore


async def execute_plan_creation(
    project: Path,
    runs: list[str],
    brief_path: Path,
    output: Path,
    events: list[str],
    fps: int,
    selection: str | None,
    preferences: dict[str, int] | None = None,
    edit_kinds: dict[str, int] | None = None,
    clip_ranges: object = None,
    creator_feedback: CreatorStructureChoice | None = None,
    campaign_rules: dict[str, object] | None = None,
    *,
    repository: Path | None = None,
    template: str | None = None,
    campaign_notes: str | None = None,
) -> dict[str, object]:
    try:
        if not runs or len(runs) != len(set(runs)):
            raise ValueError("Select unique Completed run IDs.")
        if brief_path.stat().st_size > 1_000_000:
            raise ValueError("Brief exceeds 1 MB.")
        raw = json.loads(brief_path.read_text(encoding="utf-8-sig"))
        brief = CreativeBrief.from_json(raw)
        store = await SqliteTimelineStore.open(project, read_only=True)
        try:
            timelines = tuple([await store.load_completed_timeline(run) for run in runs])
        finally:
            await store.close()
        clips = candidates(timelines, tuple(events), clip_ranges)
        visual_samples = (
            await measure_visual_samples(
                project, repository, timelines, scoring_candidates(brief, clips, fps)
            )
            if repository is not None
            else None
        )
        report = plan_creation(
            brief,
            clips,
            fps,
            preferences,
            edit_kinds,
            creator_feedback,
            transcripts={timeline.run.run_id: timeline.transcripts for timeline in timelines}
            if brief.content_type == "live_cut"
            else None,
            visual_samples=visual_samples,
            template=template,
        )
        report["brief"] = raw
        if campaign_notes is not None:
            # Local-only context, not part of the brief or a script.
            report["campaignNotes"] = campaign_notes
        if campaign_rules is not None:
            report["campaignRules"] = campaign_rules
        documents: dict[str, object] = {"plans.json": report}
        if selection is not None:
            documents["edit-decision.json"] = select_edit_decision(report, selection)
        result = write_creation(
            output, documents, (project, brief_path, *(t.run.asset.source_path for t in timelines))
        )
        return {**result, "planner": "offline-template-v1", "selected": selection}
    except (ValueError, OSError) as error:
        raise AppError("creation.invalid_input", str(error), ExitCode.INPUT) from error
