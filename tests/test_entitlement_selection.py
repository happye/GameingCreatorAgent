"""A damaged local evaluation plan is not an unlimited plan or permission to replace it."""

import json
from fractions import Fraction
from pathlib import Path

import pytest

from gamingcreator.application.entitlements import EntitlementError, plan_of
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.domain.media import MediaAsset, MediaStream
from gamingcreator.infrastructure import entitlement_usage as usage
from gamingcreator.ui import media_preparation
from gamingcreator.ui.creation_jobs import CreationJobs
from gamingcreator.ui.server import error_status


def _admit(repo, run="run"):
    asset = MediaAsset(
        "fixture",
        repo / "fake.mp4",
        "e" * 64,
        (MediaStream(0, "video", Fraction(1, 30), 0, 30),),
        Fraction(0),
        1_000_000,
        "test",
    )
    usage.admit_workspace_analysis(repo, repo / "artifacts" / "demo", run, asset)


def _refused(operation):
    with pytest.raises(AppError) as error:
        operation()
    assert error.value.code == "storage.entitlement_usage"
    assert error.value.exit_code == ExitCode.STORAGE and error_status(error.value) == 409


def test_no_selection_defaults_and_legitimate_local_changes(tmp_path):
    jobs = CreationJobs(tmp_path)
    path = jobs.root / "entitlement.json"
    assert (
        jobs.entitlement_selection() is media_preparation._entitlement_selection(tmp_path) is None
    )
    assert jobs.entitlement_summary()["plan"] == usage._analysis_plan(jobs.root) == "founder"
    assert not path.exists()
    for plan in ("free", "creator", "pro", "founder"):
        assert jobs.select_plan(plan)["plan"] == plan
        assert jobs.entitlement_selection() == media_preparation._entitlement_selection(tmp_path)
        assert jobs.entitlement_summary()["plan"] == usage._analysis_plan(jobs.root) == plan
    for invalid in ({}, {"plan": "funder"}, {"plan": []}):
        with pytest.raises(EntitlementError):
            plan_of(invalid)


@pytest.mark.parametrize(
    "raw",
    [
        b'{"plan":"free"}',
        b'\xef\xbb\xbf{"plan":"free","billing":"none-local-evaluation"}',
        b'{"plan":"free","selectedAt":"2026-12-14T08:00:01Z"}',
    ],
)
def test_old_free_selection_keeps_limits(tmp_path, raw):
    jobs = CreationJobs(tmp_path)
    path = jobs.root / "entitlement.json"
    path.write_bytes(raw)
    assert usage._analysis_plan(jobs.root) == "free"
    assert media_preparation._entitlement_selection(tmp_path)["plan"] == "free"
    info = jobs.entitlement_summary()
    assert info["monthlyAnalysisMinutes"] == 60
    assert info["watermark"] == "GamingCreator Free"
    assert path.read_bytes() == raw


@pytest.mark.parametrize(
    "raw",
    [
        b"",
        b"{}",
        b"null",
        b"[]",
        b"\xff",
        b"{",
        b'{"plan":[]}',
        b'{"plan":"wrong"}',
        b'{"plan":"free","plan":"founder"}',
        b'{"plan":"founder","billing":NaN}',
        b'{"plan":"free","billing":"paid"}',
        b'{"plan":"free","selectedAt":-Infinity}',
        b'{"plan":"free","selectedAt":1e400}',
        b'{"plan":"free","selectedAt":"broken"}',
        b'{"plan":"free","extras":{"a":1,"a":1}}',
        b'{"plan":"free","unused":0}',
        b'{"plan":"free","selectedAt":"2026-02-29T00:00:00Z"}',
        b"[" * 1100 + b"]" * 1100,
        b'{"plan":"free"}' + b" " * 16384,
    ],
)
def test_invalid_plan_preserves_original_selection_and_meter(tmp_path, raw):
    jobs = CreationJobs(tmp_path)
    _admit(tmp_path)
    meter = usage.usage_path(jobs.root)
    saved_meter = meter.read_bytes()
    path = jobs.root / "entitlement.json"
    path.write_bytes(raw)
    for operation in (
        jobs.entitlement_summary,
        lambda: jobs.check_entitlement("render", {}),
        lambda: jobs.check_entitlement("package", {}),
        lambda: media_preparation._entitlement_selection(tmp_path),
        lambda: _admit(tmp_path),
        lambda: _admit(tmp_path, "new"),
        lambda: jobs.select_plan("founder"),
    ):
        _refused(operation)
        assert meter.read_bytes() == saved_meter and path.read_bytes() == raw


@pytest.mark.parametrize("kind", ["symlink", "dangling", "directory", "hardlink"])
def test_plan_is_only_read_and_replaced_as_an_owned_regular_file(tmp_path, kind):
    jobs = CreationJobs(tmp_path)
    path = jobs.root / "entitlement.json"
    other = tmp_path / "other.json"
    original = b'{"plan":"founder"}'
    if kind != "dangling":
        other.write_bytes(original)
    if kind == "directory":
        path.mkdir()
    elif kind == "hardlink":
        path.hardlink_to(other)
    else:
        try:
            path.symlink_to(other)
        except OSError:
            pytest.skip("Platform does not allow creating symlinks")
    for operation in (
        jobs.entitlement_summary,
        lambda: media_preparation._entitlement_selection(tmp_path),
        lambda: _admit(tmp_path),
        lambda: jobs.select_plan("pro"),
    ):
        _refused(operation)
        assert not usage.usage_path(jobs.root).exists()
        assert not other.exists() if kind == "dangling" else other.read_bytes() == original
    if kind in {"symlink", "dangling"}:
        assert path.is_symlink()
    elif kind == "directory":
        assert path.is_dir()
    else:
        assert path.samefile(other)


def test_prepare_never_enqueues_under_a_bad_selection(tmp_path, monkeypatch):
    jobs = CreationJobs(tmp_path)
    path = jobs.root / "entitlement.json"
    original = json.dumps({"plan": "bad"}).encode()
    path.write_bytes(original)
    (tmp_path / "artifacts/demo").mkdir(parents=True)
    (tmp_path / "config.example.json").write_bytes(
        (Path(__file__).resolve().parents[1] / "config.example.json").read_bytes()
    )
    media = tmp_path / "clip.mp4"
    media.write_bytes(b"fixture")
    monkeypatch.setattr(media_preparation, "probe_duration_seconds", lambda *_: 1.0)
    started = []
    monkeypatch.setattr(
        media_preparation.MediaPreparationJobs, "_run", lambda *_: started.append(1)
    )
    service = media_preparation.MediaPreparationJobs(tmp_path)
    try:
        request = {
            "project": "artifacts/demo",
            "paths": [str(media)],
            "profile": "frames",
            "maxCostCny": "1",
            "timeoutSeconds": 30,
        }
        _refused(lambda: service.submit(request))
    finally:
        service.close()
    assert not started and not usage.usage_path(jobs.root).exists()
    assert path.read_bytes() == original


def test_linked_plan_parent_cannot_redirect_analysis_reservation(tmp_path):
    external = tmp_path / "other"
    external.mkdir()
    linked = tmp_path / ".cache"
    try:
        linked.symlink_to(external, target_is_directory=True)
    except OSError:
        pytest.skip("Platform does not allow creating symlinks")
    _refused(lambda: media_preparation._entitlement_selection(tmp_path))
    _refused(lambda: _admit(tmp_path))
    assert not list(external.iterdir())
