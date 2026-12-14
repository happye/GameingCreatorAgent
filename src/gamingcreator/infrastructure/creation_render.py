"""Receipt-checked local rendering for CLI and workspace jobs."""

from pathlib import Path

from gamingcreator.application.creation_subtitles import (
    ad_caption_fallback,
    build_subtitles,
    present_subtitles,
)
from gamingcreator.application.manual_selection import MANUAL_SOURCE
from gamingcreator.application.providers import CancellationContext
from gamingcreator.application.rendering import validate_render_plan
from gamingcreator.domain.creation_presentation import PresentationOptions
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.creation_files import read_creation
from gamingcreator.infrastructure.ffmpeg_render import FfmpegCreationRenderer
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore


async def execute_render_creation(
    project: Path,
    creation: Path,
    output: Path,
    renderer: FfmpegCreationRenderer,
    width: int,
    height: int,
    subtitle_mode: str = "none",
    watermark: str | None = None,
    presentation: PresentationOptions | None = None,
    word_run_id: str | None = None,
    word_result_hash: str | None = None,
    use_ad_caption_fallback: bool = False,
) -> dict[str, object]:
    try:
        if subtitle_mode not in ("none", "sidecar", "burn"):
            raise ValueError("Unknown subtitle mode.")
        edl, plans, digest = read_creation(creation)
        rows = edl.get("segments")
        if (
            not isinstance(rows, list)
            or not rows
            or any(
                not isinstance(row, dict) or not isinstance(row.get("runId"), str) for row in rows
            )
        ):
            raise ValueError("Invalid EDL segments.")
        store = await SqliteTimelineStore.open(project, read_only=True)
        try:
            timelines = tuple(
                [
                    await store.load_timeline(run, require_completed=False)
                    if edl.get("sourceMode") == MANUAL_SOURCE
                    and plans.get("sourceMode") == MANUAL_SOURCE
                    else await store.load_completed_timeline(run)
                    for run in dict.fromkeys(row["runId"] for row in rows)
                ]
            )
        finally:
            await store.close()
        plan = validate_render_plan(edl, plans, timelines)
        runs = {timeline.run.run_id: timeline for timeline in timelines}
        cues = (
            ()
            if subtitle_mode == "none"
            else present_subtitles(
                build_subtitles(plan, (), per_clip=(runs[row["runId"]].transcripts for row in rows))
            ).cues
        )
        if use_ad_caption_fallback and subtitle_mode == "burn":
            cues = ad_caption_fallback(plan, edl, cues)
        burn_cues = None
        if subtitle_mode == "burn" and (word_run_id is None) != (word_result_hash is None):
            raise AppError("asr.words_identity", "逐词结果需要完整的任务和校对码。", ExitCode.INPUT)
        if subtitle_mode == "burn" and word_run_id and word_result_hash:
            from gamingcreator.infrastructure.asr_words import (
                bound_clip_speech,
                load_trusted_asr_words,
            )

            words = await load_trusted_asr_words(
                project, word_run_id, word_result_hash, strict=True
            )
            if words and not any(clip.asset.media_id == words[0].media_id for clip in plan.clips):
                raise AppError("asr.words_identity", "逐词结果不属于成片素材。", ExitCode.INPUT)
            burned = present_subtitles(
                cues,
                words=words,
                sidecar_available=words is not None,
                plan=plan,
                per_clip=bound_clip_speech(
                    plan, words, word_run_id, (row["runId"] for row in rows)
                ),
            )
            if burned.custom_burn:
                burn_cues = burned.cues
        return await renderer.render(
            plan,
            output,
            (project, creation, *(clip.asset.source_path for clip in plan.clips)),
            CancellationContext("creation-render", 3600),
            width,
            height,
            digest,
            cues,
            subtitle_mode,
            watermark=watermark,
            presentation=presentation,
            burn_cues=burn_cues,
        )
    except (ValueError, OSError, KeyError, TypeError, StopIteration) as error:
        raise AppError("creation.render_invalid", str(error), ExitCode.INPUT) from error
