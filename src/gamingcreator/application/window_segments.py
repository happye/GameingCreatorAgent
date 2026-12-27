"""Pure identity rules for reusing vision-window results (P008 / T17).

Keys bind project, recording bytes, analysis settings identity and the ordered frame
content of one vision window. Storage lives behind the ``SegmentCache`` port; the file
implementation is ``infrastructure.window_segment_cache.WindowSegmentCache`` (TD023).
"""

from __future__ import annotations

import hashlib
import json
from typing import Any, Protocol

from gamingcreator.application.analysis_reuse import analysis_identity
from gamingcreator.application.inputs import AnalysisConfig
from gamingcreator.application.pricing import supported_vision
from gamingcreator.application.storage import StoredRun, WindowReuse
from gamingcreator.domain.models import EvidenceReference, SemanticEvent
from gamingcreator.domain.time import SourceInstant, SourceRange


class SegmentCache(Protocol):
    def load(self, key: dict[str, str]) -> list[dict[str, Any]] | None: ...

    def store(self, key: dict[str, str], events: tuple[SemanticEvent, ...]) -> object: ...

    def load_origin(self, key: dict[str, str]) -> WindowReuse | None: ...

    def store_origin(self, key: dict[str, str], origin: WindowReuse) -> None: ...


def canonical(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode(
        "utf-8"
    )


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value)).hexdigest()


def settings_digest(
    config: AnalysisConfig, pipeline_hash: str, required_stages: list[str] | tuple[str, ...]
) -> str:
    """Hash of output-shaping settings only (spending caps excluded by analysis_identity)."""
    return digest(analysis_identity(config, pipeline_hash, required_stages))


def window_digest(window: tuple[EvidenceReference, ...]) -> str:
    """Ordered frame content identity for one vision window."""
    return digest([{"evidenceId": item.evidence_id, "sha256": item.sha256} for item in window])


def reusable_window_digest(window: tuple[EvidenceReference, ...]) -> str:
    """Bind the sampled picture, original clock and transform at each frame position."""
    frames = []
    for item in window:
        point = item.source_time
        if item.kind != "image" or not isinstance(point, SourceInstant):
            raise ValueError("window_segment_cache.invalid_frame")
        frames.append((item.sha256, point.time_us, point.duration_us, item.transform_version))
    return digest(frames)


def rebind_window_events(
    events: tuple[SemanticEvent, ...],
    source: tuple[EvidenceReference, ...],
    target: tuple[EvidenceReference, ...],
    *,
    run_id: str,
    media_id: str,
) -> tuple[SemanticEvent, ...]:
    if reusable_window_digest(source) != reusable_window_digest(target):
        raise ValueError("window_segment_cache.frame_mismatch")
    references = {old.evidence_id: new.evidence_id for old, new in zip(source, target, strict=True)}
    if len(references) != len(source) or len(set(references.values())) != len(target):
        raise ValueError("window_segment_cache.duplicate_frame")
    rows = []
    for event in events:
        payload = event_payload(event)
        payload["evidenceIds"] = sorted(
            references[evidence_id] for evidence_id in event.evidence_ids
        )
        rows.append(payload)
    return remint_events(rows, run_id=run_id, media_id=media_id)


def supports_cross_run_reuse(config: AnalysisConfig) -> bool:
    return (
        config.schema_version == 2
        and supported_vision(config.provider, config.model, config.price_version)
        and config.vision_prompt_version
        in (
            "phase0-vision-v2",
            "phase0-vision-v3",
            "phase0-vision-v4",
            "phase0-vision-v5",
            "phase0-vision-v6",
            "phase0-vision-v7",
        )
    )


def reuse_window_key(run: StoredRun, window: tuple[EvidenceReference, ...]) -> dict[str, str]:
    config = run.configuration
    return cache_key(
        project="stored-timeline-v1",  # The lookup and the authoritative run are project-local.
        recording=run.asset.sha256,
        settings=settings_digest(config.analysis, config.pipeline_hash, config.required_stages),
        window=reusable_window_digest(window),
    )


def cache_key(
    *,
    project: str,
    recording: str,
    settings: str,
    window: str,
) -> dict[str, str]:
    return {
        "project": project,
        "recording": recording,
        "settings": settings,
        "window": window,
    }


def fingerprint(key: dict[str, str]) -> str:
    return digest(key)


def event_payload(event: SemanticEvent) -> dict[str, Any]:
    return {
        "sourceRange": {
            "startUs": event.source_range.start_us,
            "endUs": event.source_range.end_us,
            "durationUs": event.source_range.duration_us,
        },
        "observableFacts": list(event.observable_facts),
        "mechanicTags": list(event.mechanic_tags),
        "evidenceIds": list(event.evidence_ids),
        "modality": event.modality,
        "uncertainty": event.uncertainty,
    }


def remint_events(
    rows: list[dict[str, Any]], *, run_id: str, media_id: str
) -> tuple[SemanticEvent, ...]:
    """Rebuild run-scoped event ids the same way the vision provider does."""
    events: list[SemanticEvent] = []
    seen: set[str] = set()
    for row in rows:
        source = row["sourceRange"]
        facts = tuple(row["observableFacts"])
        tags = tuple(row["mechanicTags"])
        references = tuple(row["evidenceIds"])
        uncertainty = row.get("uncertainty")
        identity = json.dumps(
            [
                run_id,
                media_id,
                source["startUs"],
                source["endUs"],
                list(facts),
                list(tags),
                list(references),
                uncertainty,
            ],
            ensure_ascii=False,
            separators=(",", ":"),
        )
        event_id = (
            f"{run_id}:{media_id}:event:"
            + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:24]
        )
        if event_id in seen:
            raise ValueError("window_segment_cache.duplicate_event")
        seen.add(event_id)
        events.append(
            SemanticEvent(
                event_id,
                media_id,
                run_id,
                SourceRange(source["startUs"], source["endUs"], source["durationUs"]),
                facts,
                tags,
                references,
                row["modality"],
                uncertainty,
            )
        )
    return tuple(events)
