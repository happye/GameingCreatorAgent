"""Local adapter for the read-only local shot-boundary report."""

from collections.abc import Callable
from pathlib import Path

from gamingcreator.application.providers import CancellationContext
from gamingcreator.application.shot_boundaries import (
    ShotDetector,
    build_shot_report,
)
from gamingcreator.application.storage import StoredTimeline
from gamingcreator.domain.time import SourceInstant
from gamingcreator.infrastructure.local_reports import (
    load_saved_timeline,
    require_unchanged_source,
)

_SOURCE_CHANGED = "原片已不在原位置或内容已改变，未生成镜头报告。"


def saved_frames(timeline: StoredTimeline) -> tuple[tuple[str, int], ...]:
    """The run's saved images as (evidence id, source instant)."""
    return tuple(
        (item.evidence_id, item.source_time.time_us)
        for item in timeline.evidence
        if item.kind == "image" and isinstance(item.source_time, SourceInstant)
    )


async def build_run_shot_report(
    project: Path,
    run_id: str,
    detector: ShotDetector,
    *,
    before_scan: Callable[[Path], None] | None = None,
) -> dict[str, object]:
    """Scan the run's original footage locally; reads the project read-only, writes nothing.

    ``before_scan`` receives the source path once the run is loaded, before any decoding.
    """
    timeline = await load_saved_timeline(project, run_id)
    asset = timeline.run.asset
    if before_scan is not None:
        before_scan(asset.source_path)
    context = CancellationContext("detect-shots", 600 + 2 * asset.duration_us / 1_000_000)
    await require_unchanged_source(asset, context, _SOURCE_CHANGED)
    version = await detector.tool_version(context)
    samples = await detector.samples(asset, context)
    await require_unchanged_source(asset, context, _SOURCE_CHANGED)
    return build_shot_report(
        timeline.run,
        timeline.events,
        samples,
        detector.identity,
        version,
        frames=saved_frames(timeline),
        checkpoints=timeline.checkpoints,
    )
