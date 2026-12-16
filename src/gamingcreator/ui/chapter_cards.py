"""Read-only projection of chapter suggestions from one verified output and its footage."""

from pathlib import Path
from typing import Any

from gamingcreator.application.showcase_topics import (
    FACTS_ONLY_PLAN_IDS,
    denied_mention,
    supported_phrase,
)
from gamingcreator.application.storage import RunStatus, StoredTimeline
from gamingcreator.domain.creation_overlays import validate_overlay_text
from gamingcreator.infrastructure.creation_files import read_creation
from gamingcreator.infrastructure.ffmpeg_media import hash_file
from gamingcreator.infrastructure.local_paths import is_link, resolve_existing
from gamingcreator.ui.publication_jobs import HIGHLIGHT_LIMIT, _within, render_parent
from gamingcreator.ui.revision_jobs import load_chain

# A published description and a voice script are editable. Neither is evidence.
_CHAPTER_PLAN_IDS = FACTS_ONLY_PLAN_IDS | {"showcase"}
_QUERY = {
    "projectId",
    "parentJobId",
    "planId",
    "expectedRenderReceiptSha256",
    "expectedParentReceiptSha256",
}
_SOURCE = ("runId", "eventId", "mediaId", "sourceSha256", "startUs", "endUs")
_BOUND = (*_SOURCE, "evidenceIds", "topicUses", "guideStep", "scriptDraft", "uncertainty")


def _proof(
    project: Path, source: StoredTimeline, row: dict[str, Any], requested: list[str]
) -> dict[str, Any] | None:
    run = source.run
    events = [e for e in source.events if e.event_id == row["eventId"]]
    if run.status != RunStatus.COMPLETED or len(events) != 1:
        return None
    event = events[0]
    start, end = row["startUs"], row["endUs"]
    if (
        event.modality not in ("visual", "combined")
        or event.uncertainty
        or row.get("uncertainty")
        or not (
            event.run_id == run.run_id == row["runId"]
            and event.media_id == run.asset.media_id == row["mediaId"]
        )
        or run.asset.sha256 != row["sourceSha256"]
        or (start, end) != (event.source_range.start_us, event.source_range.end_us)
        or list(event.evidence_ids) != row.get("evidenceIds")
        or "；".join(event.observable_facts) != row.get("scriptDraft")
    ):
        return None
    topics = []
    quotes = []
    for use in row["topicUses"]:
        if not isinstance(use, dict):
            return None
        topic, quote = use.get("topic"), use.get("observationQuote")
        if (
            use.get("evidenceKind") != "fact"
            or not isinstance(topic, str)
            or topic not in requested
            or quote not in event.observable_facts
            or not supported_phrase(row, use)
            or ("sourceStartUs" in use or "sourceEndUs" in use)
            and (use.get("sourceStartUs"), use.get("sourceEndUs")) != (start, end)
            or any(
                denied_mention(fact, topic)
                for fact in (*event.observable_facts, *event.mechanic_tags)
            )
        ):
            return None
        topics.append(topic)
        quotes.append(quote)
    title = "、".join(topics)
    if not title or len(title) > 32 or row.get("guideStep", title) != title:
        return None
    try:
        validate_overlay_text(title)
    except ValueError:
        return None
    images = []
    evidence = {e.evidence_id: e for e in source.evidence}
    for key in event.evidence_ids:
        ref = evidence.get(key)
        if (
            ref is None
            or ref.media_id != event.media_id
            or not _within(ref.source_time, start, end)
        ):
            return None
        if ref.kind != "image":
            continue
        path = ref.artifact_path
        if (
            is_link(path)
            or not resolve_existing(path).is_relative_to(project)
            or hash_file(path) != ref.sha256
        ):
            raise ValueError("Chapter frame changed.")
        images.append(ref.sha256)
    if not images:
        return None
    return {
        **{key: row[key] for key in _SOURCE},
        "title": title,
        "observationQuotes": quotes,
        "evidenceSha256": images,
    }


def _cards(
    project: Path,
    timelines: tuple[StoredTimeline, ...],
    edl: dict[str, Any],
    report: dict[str, Any],
    frames: int,
    fps: int,
) -> list[dict[str, Any]]:
    plans = [p for p in report["plans"] if p["id"] == edl["selectedPlan"] and p["ready"]]
    if len(plans) != 1 or report.get("sourceMode") == "manual":
        return []
    originals = plans[0]["segments"]
    sources = {t.run.run_id: t for t in timelines}
    rows = edl["segments"]
    cards: list[dict[str, Any]] = []
    expected = 0
    for index, row in enumerate(rows):
        start, duration = row["outputStartFrame"], row["outputFrames"]
        overlap = row.get("transitionIn", {}).get("frames", 0)
        if (
            not all(type(n) is int for n in (start, duration, overlap))
            or start != expected - overlap
            or start < 0
            or not 0 <= overlap < duration
        ):
            raise ValueError("Invalid chapter output clock.")
        expected = start + duration
        # A transition is shared. Show a label only while one shot is on screen.
        stop = rows[index + 1]["outputStartFrame"] if index + 1 < len(rows) else frames
        first = start + overlap
        if type(stop) is not int or not first <= stop <= expected:
            raise ValueError("Invalid chapter boundaries.")
        if (
            2 * (stop - first) < fps
            or len(cards) >= HIGHLIGHT_LIMIT
            or not row.get("topicUses")
            or not isinstance(row["topicUses"], list)
            or (edl["selectedPlan"] == "guide-evidence" and not row.get("guideStep"))
        ):
            continue
        matches = [r for r in originals if all(row.get(k) == r.get(k) for k in _BOUND)]
        if len(matches) != 1:
            continue
        proof = _proof(project, sources[row["runId"]], row, report["brief"]["mandatoryTopics"])
        if proof and all(proof["title"] != card["title"] for card in cards):
            cards.append(
                {
                    **proof,
                    "ordinal": index + 1,
                    "startFrame": first,
                    "endFrame": min(stop, first + 2 * fps),
                }
            )
    if expected != frames:
        raise ValueError("Chapter selection does not cover the output.")
    return cards


def chapter_cards(jobs: Any, job_id: str, query: dict[str, str]) -> dict[str, Any]:
    """No registration, write or model call. Re-read for each explicit confirmation."""
    if set(query) != _QUERY or query["planId"] not in _CHAPTER_PLAN_IDS:
        raise ValueError("Expected a rendered showcase, guide or commentary.")
    try:
        directory = jobs.directory(job_id)
        state = jobs.read(directory / "status.json")
        project_id = query["projectId"]
        if (
            state.get("kind") != "render"
            or state.get("status") != "completed"
            or state.get("projectId") != project_id
            or state.get("parentJobId") != query["parentJobId"]
            or state.get("resultReceiptSha256") != query["expectedRenderReceiptSha256"]
        ):
            raise ValueError("Wrong render identity.")
        parent = jobs.read(jobs.directory(query["parentJobId"]) / "status.json")
        if (
            parent.get("projectId") != project_id
            or parent.get("status") != "completed"
            or parent.get("jobId") != query["parentJobId"]
            or parent.get("resultReceiptSha256") != query["expectedParentReceiptSha256"]
        ):
            raise ValueError("Wrong chapter parent.")
        chain = load_chain(jobs, query["parentJobId"], query["planId"], read_only=True)
        if chain.digest != query["expectedParentReceiptSha256"] or chain.project_id != project_id:
            raise ValueError("Chapter parent has changed.")
        verified, receipt, digest = render_parent(jobs, job_id, read_only=True)
        edl, report, selection = read_creation(jobs.safe(directory / "selection"))
        fps, frames = receipt["fpsNumerator"], receipt["frames"]
        if (
            verified["projectId"] != project_id
            or verified["parentJobId"] != query["parentJobId"]
            or digest != query["expectedRenderReceiptSha256"]
            or jobs.read(directory / "request.json")["parentReceiptSha256"] != chain.digest
            or edl != chain.edl
            or report != chain.report
            or selection != receipt["creationReceiptSha256"]
            or edl["selectedPlan"] != query["planId"]
            or receipt["fpsDenominator"] != 1
            or edl["fpsNumerator"] != fps
            or edl["fpsDenominator"] != 1
        ):
            raise ValueError("Chapter selection changed.")
        runs = {row["runId"] for row in edl["segments"]}
        timelines = tuple(t for t in chain.timelines if t.run.run_id in runs)
        for source in timelines:
            if hash_file(source.run.asset.source_path) != source.run.asset.sha256:
                raise ValueError("Chapter source has changed.")
        cards = _cards(
            resolve_existing(jobs.project(project_id)), timelines, edl, report, frames, fps
        )
        return {**query, "renderJobId": job_id, "totalFrames": frames, "fps": fps, "cards": cards}
    except (OSError, KeyError, TypeError, AttributeError, IndexError, RecursionError) as error:
        raise ValueError("Chapter evidence is incomplete.") from error
