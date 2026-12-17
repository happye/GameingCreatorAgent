"""Immutable publication versions bound to verified completed render output."""

import asyncio
import json
import unicodedata
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Any

from gamingcreator.application.ad_cut import AD_ACTIONS, retained_ad_topics
from gamingcreator.application.creation_modes import MODE_LABELS, commentary_role
from gamingcreator.application.highlight_cut import retained_highlight_topics
from gamingcreator.application.showcase_topics import (
    asserted_clause,
    denied_mention,
    supported_phrase,
    supported_step,
    topic_matches,
)
from gamingcreator.application.storage import StoredTimeline
from gamingcreator.domain.models import SemanticEvent
from gamingcreator.domain.publication import user_input_message as user_input_message  # noqa: F401
from gamingcreator.domain.publication import validate_metadata
from gamingcreator.domain.time import SourceInstant, SourceRange
from gamingcreator.infrastructure.creation_files import read_creation
from gamingcreator.infrastructure.ffmpeg_media import hash_file
from gamingcreator.infrastructure.publication_assets import extract_cover, validate_png
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.ui.media import MediaResource

FILES = {
    "cover.png": "image/png",
    "title.txt": "text/plain; charset=utf-8",
    "description.txt": "text/plain; charset=utf-8",
    "tags.json": "application/json",
    "publication.json": "application/json",
}


def render_parent(
    jobs: Any, job_id: str, *, read_only: bool = False
) -> tuple[dict[str, Any], dict[str, Any], str]:
    directory = jobs.directory(job_id)
    state = jobs.read(directory / "status.json")
    if state.get("kind") != "render" or state.get("status") != "completed":
        raise ValueError("Publication requires a completed render")
    verified = (
        jobs.verify(directory, state, read_only=True)
        if read_only
        else jobs.verify(directory, state)
    )
    receipt = jobs.read(directory / "result/receipt.json")
    for key in ("frames", "fpsNumerator", "fpsDenominator", "width", "height"):
        if type(receipt.get(key)) is not int or receipt[key] <= 0:
            raise ValueError("Render has no valid output clock")
    return verified, receipt, verified["resultReceiptSha256"]


def prepare(jobs: Any, request: dict[str, Any]) -> tuple[str, str]:
    state, receipt, digest = render_parent(jobs, request["renderJobId"])
    if request["expectedRenderReceiptSha256"] != digest:
        raise ValueError("Render receipt changed")
    validate_metadata(request, receipt["frames"])
    return state["projectId"], digest


def copy_inputs(jobs: Any, job_id: str) -> tuple[str, dict[str, Any], list[Any], float]:
    """Project, brief, rendered segments and output fps of a completed render (AI copy)."""
    state, receipt, _ = render_parent(jobs, job_id)
    edl, report, _ = read_creation(jobs.safe(jobs.directory(job_id) / "selection"))
    fps = receipt["fpsNumerator"] / receipt["fpsDenominator"]
    return state["projectId"], report["brief"], list(edl.get("segments") or []), fps


def snapshot(jobs: Any, job_id: str) -> dict[str, Any]:
    directory = jobs.directory(job_id)
    state = jobs.read(directory / "status.json")
    if state["kind"] == "publication":
        if state["status"] != "completed":
            raise ValueError("Publication is not complete")
        verified = jobs.verify(directory, state)
        publication = verified["publication"]
        render_dir = jobs.directory(publication["renderJobId"])
        receipt = jobs.read(render_dir / "result/receipt.json")
        edl, report, digest = read_creation(jobs.safe(render_dir / "selection"))
        if digest != receipt["creationReceiptSha256"]:
            raise ValueError("Render selection changed")
        return {
            **publication,
            "publicationJobId": job_id,
            "publicationReceiptSha256": verified["resultReceiptSha256"],
            "contentShots": asyncio.run(content_shots(jobs.project(state["projectId"]), edl)),
            "targetPlatforms": report["brief"].get("platforms", []),
            **_campaign_context(report),
        }
    _, receipt, digest = render_parent(jobs, job_id)
    edl, report, selection_digest = read_creation(jobs.safe(directory / "selection"))
    if selection_digest != receipt["creationReceiptSha256"]:
        raise ValueError("Render selection changed")
    brief = report["brief"]
    fps = receipt["fpsNumerator"] / receipt["fpsDenominator"]
    guide = edl.get("selectedPlan") == "guide-evidence"
    showcase = edl.get("selectedPlan") == "showcase" and any(
        plan.get("id") == "showcase" and plan.get("topicCoverageBasis") == "source-matched"
        for plan in report["plans"]
    )
    segments = edl.get("segments") or []
    highlight = brief.get("contentType") == "highlight"
    if guide or showcase:
        timelines = (
            []
            if edl.get("sourceMode") == "manual"
            else asyncio.run(_source_timelines(jobs.project(state["projectId"]), segments))
        )
        segments = evidenced_segments(segments, timelines, showcase=showcase)
    if highlight and any(row.get("topicUses") for row in segments):
        timelines = asyncio.run(_source_timelines(jobs.project(state["projectId"]), segments))
        segments = _evidenced_highlight_segments(segments, timelines, receipt)
    copy = draft_copy(
        brief,
        segments,
        fps,
        evidenced_showcase=showcase,
        sequential_plan=edl.get("selectedPlan", ""),
        evidenced_guide=guide,
        evidenced_commentary=edl.get("selectedPlan") == "commentary-evidence",
        evidenced_highlight=highlight,
        ad_plan=edl.get("selectedPlan", ""),
    )
    campaign = _campaign_context(report)
    if "campaignRules" in campaign:
        tags = campaign["campaignRules"]["fields"].get("requiredTopics", [])
        copy["tags"] = list(dict.fromkeys([*(row["value"] for row in tags), *copy["tags"]]))[:20]
    return {
        "publicationJobId": None,
        "publicationReceiptSha256": None,
        "renderJobId": job_id,
        "expectedRenderReceiptSha256": digest,
        "coverFrame": 0,
        "targetPlatforms": brief.get("platforms", []),
        **copy,
        **campaign,
        **clock(receipt),
        "videoUrl": "/api/creation/jobs/" + job_id + "/video",
        "draftStatus": "editable-template-not-ai",
        "generationMode": "local_template",
        "draft": True,
        "metadataOrigin": "brief_template",
        "qualityStatus": "unreviewed",
    }


def _campaign_context(report: dict[str, Any]) -> dict[str, Any]:
    # Reopen notes from the rendered revision, never from the current editable draft.
    context: dict[str, Any] = {
        key: report[key] for key in ("campaignRules", "campaignNotes") if key in report
    }
    if "campaignRules" in context:
        context["campaignPlatform"] = report["brief"]["platforms"][0]
    return context


def _source_bounds(source: SourceInstant | SourceRange) -> tuple[int, int]:
    if isinstance(source, SourceInstant):
        return source.time_us, source.time_us + 1
    return source.start_us, source.end_us


def _within(source: SourceInstant | SourceRange, start: int, end: int) -> bool:
    first, last = _source_bounds(source)
    return start <= first and last <= end


def recommend_shots(jobs: Any, request: Any) -> dict[str, Any]:
    from gamingcreator.application.publication_shot_ranking import rank_shots
    from gamingcreator.infrastructure.local_embeddings import LocalEmbeddingProvider

    if (
        not isinstance(request, dict)
        or set(request) != {"publicationJobId", "expectedPublicationReceiptSha256", "theme"}
        or not all(isinstance(value, str) for value in request.values())
        or not 0 < len(request["theme"].strip()) <= 160
    ):
        raise ValueError("请输入 1–160 字主题，并选择已保存的发布版本。")
    job_id = request["publicationJobId"]
    saved = snapshot(jobs, job_id)
    if (
        saved["publicationJobId"] != job_id
        or saved["publicationReceiptSha256"] != request["expectedPublicationReceiptSha256"]
    ):
        raise ValueError("发布版本已更改，请重新打开。")
    shots = [row for row in saved["contentShots"] if row["description"]]
    ranked = (
        asyncio.run(
            rank_shots(
                LocalEmbeddingProvider.from_manifest(jobs.repository),
                job_id,
                request["theme"].strip(),
                shots,
            )
        )
        if shots
        else []
    )
    return {
        "publicationJobId": job_id,
        "publicationReceiptSha256": saved["publicationReceiptSha256"],
        "shots": ranked,
    }


async def content_shots(project: Path, edl: dict[str, Any]) -> list[dict[str, Any]]:
    """Project only descriptions whose evidence still lies inside the rendered shot."""
    if edl.get("sourceMode") == "manual":
        return []
    rows = edl["segments"]
    return _content_shots(rows, await _source_timelines(project, rows))


async def _source_timelines(project: Path, rows: Sequence[dict[str, Any]]) -> list[StoredTimeline]:
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        return [
            await store.load_completed_timeline(run)
            for run in dict.fromkeys(row["runId"] for row in rows)
        ]
    finally:
        await store.close()


def single_highlight_witnesses(
    rows: Sequence[dict[str, Any]], timelines: Sequence[StoredTimeline]
) -> dict[int, tuple[str, int]]:
    images = {
        (timeline.run.run_id, ref.evidence_id): ref
        for timeline in timelines
        for ref in timeline.evidence
        if ref.kind == "image"
    }
    result = {}
    for index, row in enumerate(rows):
        if not row.get("topicUses"):
            continue
        refs = [
            images[(row["runId"], key)]
            for key in row["evidenceIds"]
            if (row["runId"], key) in images
        ]
        if len(refs) == 1:
            image = refs[0]
            point = image.source_time
            if image.media_id == row["mediaId"] and isinstance(point, SourceInstant):
                result[index] = (image.evidence_id, point.time_us)
    return result


def _evidenced_highlight_segments(
    rows: list[dict[str, Any]], timelines: Sequence[StoredTimeline], receipt: dict[str, Any]
) -> list[dict[str, Any]]:
    kept = {
        row["outputStartFrame"] for row, _ in _observed_shots(rows, timelines, visual_only=True)
    }
    single = single_highlight_witnesses(rows, timelines)
    verified = {
        (row["clipIndex"], row["evidenceId"], row["sourceUs"])
        for row in receipt.get("highlightFrameWitnesses", [])
        if row["status"] == "retained"
    }
    return [
        row
        if row["outputStartFrame"] in kept
        and (index not in single or (index, *single[index]) in verified)
        else {**row, "topicUses": []}
        for index, row in enumerate(rows)
    ]


def evidenced_segments(
    rows: Sequence[dict[str, Any]], timelines: Sequence[StoredTimeline], *, showcase: bool
) -> list[dict[str, Any]]:
    """Project retained showcase topics or guide steps into new template inputs only."""
    supported = {
        row["outputStartFrame"]: event
        for row, event in _observed_shots(rows, timelines, require_image=True)
    }
    if showcase:
        projected = []
        for row in rows:
            uses = row.get("topicUses", [])
            if uses:
                event = supported.get(row["outputStartFrame"])
                kept = _uncontradicted_uses(row, event) if event is not None else []
                if not kept:
                    # Otherwise the template falls back to reading the old scene summary.
                    row = {**row, "topicUses": [], "scriptDraft": ""}
                elif len(kept) != len(uses):
                    # Tag-based narration can also read a scene detail from the old summary.
                    rejected = [use["topic"] for use in uses if use not in kept]
                    summary = "；".join(
                        fact
                        for fact in row["scriptDraft"].split("；")
                        if not any(topic_matches(fact, topic) for topic in rejected)
                    )
                    row = {**row, "topicUses": kept, "scriptDraft": summary}
            projected.append(row)
        return projected
    projected = []
    for row in rows:
        event = supported.get(row["outputStartFrame"])
        if event is None:
            projected.append({**row, "guideStep": ""})
            continue
        if not row.get("guideStep"):
            projected.append(row)
            continue
        uses = row.get("topicUses", [])
        kept = _uncontradicted_uses(row, event)
        projected.append(
            {**row, "topicUses": kept, "guideStep": "、".join(use["topic"] for use in kept)}
            if len(kept) != len(uses)
            else row
        )
    return projected


def _uncontradicted_uses(row: dict[str, Any], event: SemanticEvent) -> list[dict[str, Any]]:
    findings = (*event.observable_facts, *event.mechanic_tags)
    return [
        use
        for use in row.get("topicUses", [])
        if not any(denied_mention(fact, use["topic"]) for fact in findings)
    ]


def attach_guide_step_evidence(
    rows: Sequence[dict[str, Any]], timelines: Sequence[StoredTimeline]
) -> None:
    """Attach the required source span to detached editor rows, never to the edit receipt."""
    steps = [row for row in rows if row.get("guideStep")]
    for row, event, start, end in _shot_evidence(steps, timelines, require_image=True):
        if label := supported_step({**row, "topicUses": _uncontradicted_uses(row, event)}):
            row["guideStepEvidence"] = {"label": label, "startUs": start, "endUs": end}


def _content_shots(
    rows: Sequence[dict[str, Any]], timelines: Sequence[StoredTimeline]
) -> list[dict[str, Any]]:
    return [
        {
            "startFrame": row["outputStartFrame"],
            "endFrame": row["outputStartFrame"] + row["outputFrames"],
            "description": _clean("；".join(event.observable_facts), 300),
        }
        for row, event in _observed_shots(rows, timelines)
    ]


def _observed_shots(
    rows: Sequence[dict[str, Any]],
    timelines: Sequence[StoredTimeline],
    *,
    require_image: bool = False,
    visual_only: bool = False,
) -> Iterator[tuple[dict[str, Any], SemanticEvent]]:
    for row, event, start, end in _shot_evidence(
        rows, timelines, require_image=require_image, visual_only=visual_only
    ):
        if row["startUs"] <= start and end <= row["endUs"]:
            yield row, event


def _shot_evidence(
    rows: Sequence[dict[str, Any]],
    timelines: Sequence[StoredTimeline],
    *,
    require_image: bool,
    visual_only: bool = False,
) -> Iterator[tuple[dict[str, Any], SemanticEvent, int, int]]:
    evidence = {item.evidence_id: item for t in timelines for item in t.evidence}
    events = {event.event_id: event for t in timelines for event in t.events}
    for row in rows:
        event = events.get(row["eventId"])
        if event is None or not event.evidence_ids:
            continue
        refs = [evidence[key] for key in event.evidence_ids if key in evidence]
        if len(refs) != len(event.evidence_ids) or (
            require_image and not any(ref.kind == "image" for ref in refs)
        ):
            continue
        images = [ref for ref in refs if ref.kind == "image"] if visual_only else []
        bounds = [_source_bounds(ref.source_time) for ref in images or refs]
        yield row, event, min(start for start, _ in bounds), max(end for _, end in bounds)


HIGHLIGHT_LIMIT = 6


def _clean(value: object, limit: int) -> str:
    text = value if isinstance(value, str) else ""
    return "".join(c for c in text if unicodedata.category(c) != "Cc")[:limit]


NEWCOMER = ("新玩家", "新手", "萌新", "小白")


def _timestamp(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 60:02d}:{whole % 60:02d}"


def _showcase_topics(rows: list[Any], requested: list[str]) -> list[str]:
    """Only promote a retained observation or exact source tag in the current cut."""
    found = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        for use in row.get("topicUses", []):
            topic, quote = use.get("topic"), use.get("observationQuote")
            if topic not in requested or topic in found or not isinstance(quote, str):
                continue
            if supported_phrase(row, use):
                found.append(topic)
    return found


def _commentary_topics(row: dict[str, Any]) -> list[str]:
    return [
        use["topic"]
        for use in row.get("topicUses", [])
        if use.get("evidenceKind") == "fact" and supported_phrase(row, use)
    ]


def _publication_topics(
    brief: dict[str, Any], segments: list[Any], evidenced_showcase: bool, evidenced_guide: bool
) -> list[str]:
    topics = [t for t in (_clean(x, 50).strip() for x in brief.get("mandatoryTopics") or []) if t]
    if brief.get("contentType") == "campaign":
        topics = [
            topic
            for topic in topics
            if any(
                isinstance(row, dict) and asserted_clause(row.get("scriptDraft") or "", topic)
                for row in segments
            )
        ]
    if evidenced_showcase:
        topics = _showcase_topics(segments, topics)
    if evidenced_guide:
        topics = list(
            dict.fromkeys(
                _clean(step, 50).strip()
                for row in segments
                if isinstance(row, dict) and (step := supported_step(row))
            )
        )
    return topics


def draft_copy(
    brief: dict[str, Any],
    segments: list[Any],
    fps: float | None = None,
    *,
    sequential_plan: str = "",
    evidenced_showcase: bool = False,
    evidenced_guide: bool = False,
    evidenced_commentary: bool = False,
    evidenced_highlight: bool = False,
    ad_plan: str = "",
) -> dict[str, Any]:
    """Editable local template from the structured brief and the rendered shots.

    J1 2026-11-11: the title is no longer the raw brief sentence and the description is an
    intro plus a timestamped chapter list instead of piled-up analysis text. No model writes
    anything here.
    """
    game = _clean(brief["game"], 100).strip()
    label = MODE_LABELS.get(brief["contentType"], brief["contentType"])
    topics = _publication_topics(brief, segments, evidenced_showcase, evidenced_guide)
    is_ad = brief.get("contentType") == "ad"
    source_bound = evidenced_highlight or is_ad
    evidenced_scenes = evidenced_commentary or source_bound
    scene_topics = (
        retained_ad_topics
        if is_ad
        else retained_highlight_topics
        if source_bound
        else _commentary_topics
    )
    if evidenced_scenes:
        topics = list(
            dict.fromkeys(
                _clean(topic, 50).strip()
                for row in segments
                if isinstance(row, dict)
                for topic in scene_topics(row)
            )
        )
    audience = _clean(brief.get("audience"), 20).strip()
    title = f"{game}｜{label}" + (f"：{'、'.join(topics[:3])}" if topics else "")
    if audience in NEWCOMER:
        title = "【新手向】" + title
    intro = (
        f"这期{('给' + audience) if audience else ''}带来{f'《{game}》的' if game else ''}{label}"
    )
    intro += f"，重点讲{'、'.join(topics)}。" if topics else "。"
    if is_ad:
        intro += f"\n{AD_ACTIONS.get(ad_plan, '现在就来体验')}。"
    chapters: list[str] = []
    elapsed = 0.0
    for index, segment in enumerate(segments):
        row = segment if isinstance(segment, dict) else {}
        role = _clean(row.get("role"), 40).strip()
        fact = _clean(row.get("scriptDraft"), 400).split("；")[0].strip().rstrip("。")[:40]
        name = role if role and role != "镜头" else fact
        if brief.get("contentType") == "campaign" and role.startswith("活动主题："):
            if not asserted_clause(row.get("scriptDraft") or "", role.removeprefix("活动主题：")):
                name = "活动片段"
        stamp = _timestamp(elapsed) + " " if fps else ""
        if sequential_plan == "guide-steps":
            name = f"第{index + 1}步"
        elif sequential_plan == "live-cut":
            name = f"实况{index + 1}"
        elif sequential_plan == "commentary-segments":
            name = commentary_role(index, len(segments))
        if evidenced_guide:
            topic = _clean(supported_step(row), 100).strip()
            name = f"第{len(chapters) + 1}步 {topic}" if topic else ""
        if evidenced_scenes:
            name = _clean("、".join(scene_topics(row)), 60).strip()
        if fps and type(row.get("outputStartFrame")) is int:
            stamp = _timestamp(row["outputStartFrame"] / fps) + " "
        chapter = stamp + name
        duplicate = (
            chapter in chapters
            if evidenced_highlight
            else any(line.endswith(" " + name) or line == name for line in chapters)
        )
        if name and not duplicate:
            chapters.append(chapter)
        frames = row.get("outputFrames")
        elapsed += frames / fps if fps and isinstance(frames, int) else 0
        if len(chapters) == HIGHLIGHT_LIMIT:
            break
    description = intro + ("\n\n本期内容：\n" + "\n".join(chapters) if chapters else "")
    tags = [game, label, *topics]
    return {
        "title": _clean(title, 80) or "创作视频",
        "description": description[:5000],
        "tags": list(dict.fromkeys(t for t in (_clean(x, 50).strip() for x in tags) if t))[:20],
    }


def clock(receipt: dict[str, Any]) -> dict[str, Any]:
    return {
        "frames": receipt["frames"],
        "fps": {"numerator": receipt["fpsNumerator"], "denominator": receipt["fpsDenominator"]},
        "width": receipt["width"],
        "height": receipt["height"],
    }


def expected_snapshot(request: dict[str, Any], receipt: dict[str, Any]) -> dict[str, Any]:
    return {
        **{
            key: request[key]
            for key in (
                "renderJobId",
                "expectedRenderReceiptSha256",
                "coverFrame",
                "title",
                "description",
                "tags",
            )
        },
        **clock(receipt),
        **({"coverTitle": request["coverTitle"]} if "coverTitle" in request else {}),
        "videoUrl": "/api/creation/jobs/" + request["renderJobId"] + "/video",
        "draftStatus": "editable-template-not-ai",
        "generationMode": "local_template",
        "draft": False,
        "metadataOrigin": "user_edited_template",
        "qualityStatus": "unreviewed",
    }


async def save_publication(jobs: Any, directory: Path, request: dict[str, Any]) -> None:
    # Revision verification runs its own source-check loop; keep it off this loop.
    _, parent, digest = await asyncio.to_thread(render_parent, jobs, request["renderJobId"])
    validate_metadata(request, parent["frames"])
    if digest != request["expectedRenderReceiptSha256"]:
        raise ValueError("Render changed")
    target = jobs.safe(directory / "result")
    target.mkdir()
    video = jobs.safe(jobs.directory(request["renderJobId"]) / "result/video.mp4")
    title = request.get("coverTitle", "").strip()
    cover_options = {"title": title} if title else {}
    await extract_cover(
        jobs.repository,
        video,
        jobs.safe(target / "cover.png"),
        request["coverFrame"],
        parent["width"],
        parent["height"],
        **cover_options,
    )
    for name, text in (
        ("title.txt", request["title"]),
        ("description.txt", request["description"]),
        ("tags.json", json.dumps(request["tags"], ensure_ascii=False)),
    ):
        with jobs.safe(target / name).open("x", encoding="utf-8", newline="") as handle:
            handle.write(text)
    jobs.save(target / "publication.json", expected_snapshot(request, parent))
    # Check again after decoding: the parent cannot silently change during extraction.
    _, current, current_digest = await asyncio.to_thread(
        render_parent, jobs, request["renderJobId"]
    )
    if current_digest != digest or current != parent:
        raise ValueError("Render changed during cover extraction")
    result = {
        "schemaVersion": "creation-publication-receipt-v1",
        "status": "completed",
        "parentRenderReceiptSha256": digest,
        "renderVideoSha256": parent["files"]["video.mp4"],
        "coverFrame": request["coverFrame"],
        **({"coverTitle": request["coverTitle"]} if "coverTitle" in request else {}),
        **clock(parent),
        "files": {name: hash_file(jobs.safe(target / name)) for name in FILES},
    }
    jobs.save(target / "receipt.json", result)


def verify_publication(
    jobs: Any,
    directory: Path,
    state: dict[str, Any],
    stored: dict[str, Any],
    receipt: dict[str, Any],
) -> None:
    request = stored["request"]
    parent_state, parent, digest = render_parent(jobs, request["renderJobId"])
    validate_metadata(request, parent["frames"])
    if (
        state["parentJobId"] != request["renderJobId"]
        or state["projectId"] != parent_state["projectId"]
        or stored["parentReceiptSha256"] != digest
        or request["expectedRenderReceiptSha256"] != digest
        or receipt.get("schemaVersion") != "creation-publication-receipt-v1"
        or receipt.get("status") != "completed"
        or receipt.get("parentRenderReceiptSha256") != digest
        or receipt.get("renderVideoSha256") != parent["files"]["video.mp4"]
        or receipt.get("coverFrame") != request["coverFrame"]
        or ("coverTitle" in receipt) != ("coverTitle" in request)
        or receipt.get("coverTitle") != request.get("coverTitle")
        or any(receipt.get(key) != value for key, value in clock(parent).items())
        or set(receipt.get("files", {})) != set(FILES)
    ):
        raise ValueError("Publication identity changed")
    target = directory / "result"
    for name in FILES:
        if hash_file(jobs.safe(target / name)) != receipt["files"][name]:
            raise ValueError("Publication artifact changed")
    expected = expected_snapshot(request, parent)
    if jobs.read(target / "publication.json") != expected:
        raise ValueError("Publication metadata changed")
    for name, value in (
        ("title.txt", request["title"]),
        ("description.txt", request["description"]),
        ("tags.json", json.dumps(request["tags"], ensure_ascii=False)),
    ):
        if jobs.safe(target / name).read_bytes().decode("utf-8") != value:
            raise ValueError("Publication text changed")
    validate_png(jobs.safe(target / "cover.png"), parent["width"], parent["height"])
    state["publication"] = expected
    state["publicationArtifacts"] = {
        name: {
            "url": f"/api/creation/jobs/{directory.name}/publication-files/{name}",
            "sha256": receipt["files"][name],
            "mediaType": FILES[name],
        }
        for name in FILES
    }


def resource(jobs: Any, job_id: str, name: str) -> MediaResource:
    if name not in FILES:
        raise ValueError("Unknown publication file")
    state = jobs.get(job_id)
    if state["kind"] != "publication" or state["status"] != "completed":
        raise ValueError("Publication has no valid artifacts")
    return MediaResource(
        jobs.safe(jobs.directory(job_id) / "result" / name),
        state["publicationArtifacts"][name]["sha256"],
        FILES[name],
    )
