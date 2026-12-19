"""Read-only draft subtitle projection through the export pipeline."""

import asyncio
from dataclasses import replace
from typing import Any

from gamingcreator.application.creation_editing import validate_revision
from gamingcreator.application.creation_replacements import validate_revision_v4
from gamingcreator.application.creation_subtitles import (
    occupies_burn_frame,
    present_subtitles,
    subtitle_layout,
)
from gamingcreator.application.edit_decision import select_edit_decision
from gamingcreator.domain.creation_subtitles import quantize_srt
from gamingcreator.infrastructure.asr_words import (
    parse_word_highlight_bindings,
    present_bound_word_highlights,
)
from gamingcreator.infrastructure.ffmpeg_render import caption_pages, escape_ass_text
from gamingcreator.ui import narration_jobs
from gamingcreator.ui.revision_jobs import (
    Chain,
    load_chain,
    prepare_revision,
    replacement_clip_ids,
    resolve_overrides,
    revision_subtitles,
)


def preview(jobs: Any, request: dict[str, Any]) -> dict[str, Any]:
    required = {
        "projectId",
        "parentJobId",
        "planId",
        "expectedParentReceiptSha256",
        "clips",
        "subtitleMode",
    }
    allowed = required | {
        "subtitleOverrides",
        "narration",
        "candidateManifestSha256",
        "replacements",
        "insertions",
        "wordHighlights",
        "asrWords",
        "asrWordBindings",
        "allowSourceOnlyOnOverflow",
        "layout",
    }
    if not isinstance(request, dict) or not required <= request.keys() or request.keys() - allowed:
        raise ValueError("Expected draft subtitle preview fields")
    allow_source_only = request.get("allowSourceOnlyOnOverflow", False)
    if type(allow_source_only) is not bool:
        raise ValueError("Expected draft subtitle preview fields")
    # Existing preview clients may send a null single binding.
    binding_request = request
    if "asrWordBindings" not in request and request.get("asrWords") is None:
        binding_request = {key: value for key, value in request.items() if key != "asrWords"}
    try:
        word_on, bindings = parse_word_highlight_bindings(binding_request)
    except ValueError:
        raise ValueError("Expected draft subtitle preview fields") from None
    mode = request["subtitleMode"]
    if mode not in ("none", "sidecar", "burn"):
        raise ValueError("Unknown subtitle mode")
    chain = load_chain(jobs, request["parentJobId"], request["planId"], read_only=True)
    if (
        chain.project_id != request["projectId"]
        or chain.digest != request["expectedParentReceiptSha256"]
    ):
        raise ValueError("Draft parent or project changed")
    revised, manifest = prepare_revision(jobs, request, chain)
    timelines = chain.timelines
    if manifest is not None:
        from gamingcreator.ui.replacement_jobs import manifest_for_chain

        _, timelines = manifest_for_chain(jobs, chain)
        from gamingcreator.application.creation_insertions import validate_revision_v5

        validator: Any = validate_revision_v5 if "insertions" in request else validate_revision_v4
        plan = validator(
            chain.edl,
            revised,
            chain.root_sha,
            chain.digest,
            request["clips"],
            request["replacements"],
            *([request["insertions"]] if "insertions" in request else []),
            manifest,
            timelines,
        )
    else:
        plan = validate_revision(
            select_edit_decision(chain.report, chain.plan_id),
            chain.report,
            chain.edl,
            revised,
            timelines,
            chain.root_sha,
        )
    overrides = resolve_overrides(request, chain.subtitle_overrides, revised, chain.root_sha)
    draft = replace(
        chain, edl=revised, plan=plan, timelines=timelines, subtitle_overrides=overrides
    )
    projected, omitted = _project_narration(jobs, request, draft, allow_source_only)
    cues = revision_subtitles(projected, mode)
    replacements = replacement_clip_ids(revised)
    reserved = [
        index
        for index, clip in enumerate(request["clips"])
        if any(
            item["clipId"] == replacements.get(clip["clipId"], clip["clipId"]) for item in overrides
        )
    ]
    # SRT stays the saved segment track, even if an older client sends word timings.
    presentation = (
        asyncio.run(
            present_bound_word_highlights(
                jobs.project(request["projectId"]),
                plan,
                cues,
                bindings,
                (row["runId"] for row in revised["segments"]),
                reserved,
                legacy_preview="asrWords" in request,
            )
        )
        if mode == "burn" and word_on and bindings
        else present_subtitles(cues)
    )
    saved = quantize_srt(presentation.cues)
    clip_ids = [clip["clipId"] for clip in request["clips"]]

    def clip_id(index: object) -> dict[str, str]:
        if type(index) is not int or index < 0 or index >= len(clip_ids):
            return {}
        return {"clipId": clip_ids[index]}

    scale = 100 if mode == "burn" else 1000
    # ASS changes lanes at overlap edges. SRT has no layout: each entry
    # must stay intact for the clickable timeline, including narration.
    events = (
        subtitle_layout(saved, scale)
        if mode == "burn"
        else ((cue.start, cue.end, cue, 0) for cue in saved)
    )
    layout = request.get("layout") if mode == "burn" else None
    if layout is not None and not (
        isinstance(layout, dict)
        and layout.get("style") in ("standard", "large", "boxed")
        and all(type(layout.get(k)) is int and 16 <= layout[k] <= 8192 for k in ("width", "height"))
    ):
        raise ValueError("字幕画幅或样式无效")
    result = []
    display = []
    for start, end, cue, lane in events:
        if mode == "burn" and not occupies_burn_frame(start, end, plan.fps, plan.frames):
            continue
        row = {
            "startUs": int(start * scale) * (1000000 // scale),
            "endUs": int(end * scale) * (1000000 // scale),
            "text": escape_ass_text(cue.text) if mode == "burn" else cue.text,
            "lifted": bool(lane),
            **({"lane": lane} if lane > 1 else {}),
            **({"source": "narration"} if cue.clip_index is None else clip_id(cue.clip_index)),
        }
        result.append(row)
        if layout:
            for left, right, text in caption_pages(
                start, end, row["text"], layout["width"], layout["height"], layout["style"]
            ):
                display.append(
                    {
                        **row,
                        "startUs": int(left * 100) * 10000,
                        "endUs": int(right * 100) * 10000,
                        "text": text.replace(r"\N", "\n"),
                    }
                )
    return {
        "cues": result,
        **({"displayCues": display} if layout and display != result else {}),
        **({"narrationOmitted": "too-long"} if omitted else {}),
        "mode": mode,
        "subtitleSource": presentation.source,
        "wordHighlights": presentation.word_highlights,
    }


def _project_narration(
    jobs: Any, request: dict[str, Any], draft: Chain, allow_source_only: bool
) -> tuple[Chain, bool]:
    parent = draft.narration
    if "narration" not in request and not (allow_source_only and parent is not None):
        return draft, False
    try:
        narration = narration_jobs.resolve(
            jobs,
            request,
            parent,
            draft.project_id,
            draft.plan.frames,
            draft.plan.fps,
            read_only=True,
            placement_context=(draft.digest, draft.plan_id, draft.root_sha, draft.edl),
        )
    except narration_jobs.NarrationOverrun:
        # Only omit an untouched, verified parent binding from this projection.
        if (
            not allow_source_only
            or parent is None
            or ("narration" in request and request["narration"] != parent.to_json())
        ):
            raise
        return replace(draft, narration=None, narration_asset=None), True
    if narration == parent:
        return draft, False
    artifact = (
        None
        if narration is None
        else narration_jobs.asset(jobs, narration, draft.project_id, read_only=True)
    )
    return replace(draft, narration=narration, narration_asset=artifact), False
