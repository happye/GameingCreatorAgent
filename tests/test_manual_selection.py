"""Manual edits to prepared originals keep source identity and never claim analysis evidence."""

from copy import deepcopy
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace

import pytest

from gamingcreator.application.edit_decision import select_edit_decision
from gamingcreator.application.manual_selection import build_manual_report
from gamingcreator.application.rendering import validate_render_plan
from gamingcreator.application.storage import RunStatus, StageStatus
from gamingcreator.domain.media import MediaAsset, MediaStream


def prepared_source(label, *, ready=True):
    run_id = label * 32
    sha256 = label * 64
    video = MediaStream(0, "video", Fraction(1, 1000), 500, 4000)
    audio = MediaStream(1, "audio", Fraction(1, 1000), 0, 4500)
    asset = MediaAsset(
        sha256, Path(f"{label}.mp4"), sha256, (video, audio), Fraction(0), 4_500_000, "probe"
    )
    timeline = SimpleNamespace(
        run=SimpleNamespace(run_id=run_id, asset=asset, status=RunStatus.PENDING),
        checkpoints=(
            SimpleNamespace(
                stage_id="media", status=StageStatus.COMPLETED if ready else StageStatus.RUNNING
            ),
        ),
    )
    choice = {"runId": run_id, "sourceSha256": sha256, "startUs": 700_000, "endUs": 1_432_000}
    return timeline, choice


def test_manual_plan_preserves_user_order_and_complete_frames():
    a, first = prepared_source("a")
    b, second = prepared_source("b")
    sources = (a, b)
    report = build_manual_report([second, first], sources, {"targetDuration": 2})
    edl = select_edit_decision(report, "manual")
    plan = validate_render_plan(edl, report, sources)
    assert [clip.asset.sha256 for clip in plan.clips] == [
        second["sourceSha256"],
        first["sourceSha256"],
    ]
    assert plan.frames == 42 and plan.start_frames == (0, 21)
    assert all(clip.source_range.start_us == 700_000 for clip in plan.clips)
    assert all(clip.source_range.end_us == 1_400_000 for clip in plan.clips)
    assert report["understandingVerified"] is False
    assert all("eventId" not in row and row["evidenceIds"] == [] for row in edl["segments"])
    forged = deepcopy(report)
    forged["plans"][0]["segments"][0]["evidenceIds"] = ["invented"]
    with pytest.raises(ValueError, match="identity"):
        validate_render_plan(select_edit_decision(forged, "manual"), forged, sources)
    with pytest.raises(ValueError, match="Manual selection and report do not match"):
        validate_render_plan({k: v for k, v in edl.items() if k != "sourceMode"}, report, sources)


def test_manual_plan_rejects_wrong_source_and_unprepared_footage():
    timeline, clip = prepared_source("a", ready=False)
    brief = {"targetDuration": 1}
    with pytest.raises(ValueError, match="准备"):
        build_manual_report([clip], (timeline,), brief)
    timeline, clip = prepared_source("a")
    with pytest.raises(ValueError, match="匹配"):
        build_manual_report([{**clip, "sourceSha256": "b" * 64}], (timeline,), brief)
    with pytest.raises(ValueError, match="超出"):
        build_manual_report([{**clip, "startUs": 499_999}], (timeline,), brief)
