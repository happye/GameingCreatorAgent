"""Offline Linux pilot. Most checks need neither the optional runtime nor a voice model."""

import asyncio
import json
import shutil
import sys
import wave
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import urlencode
from uuid import uuid4

import pytest
from f_mixed_sources import http_json, wait_job
from test_inspection_http import workspace

from gamingcreator.application.narration import NarrationRequest
from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.errors import AppError
from gamingcreator.infrastructure import piper_local as piper
from gamingcreator.infrastructure import sapi_narration as assets
from gamingcreator.ui import narration_jobs, narration_segment_jobs

VOICE = piper.VOICE.voice_id
TEXT = "开场。\n收尾！"
PROJECT = "artifacts/project"
ROOT = Path(__file__).resolve().parents[1]


def test_segment_custom_voice_and_platform_guards(tmp_path):
    jobs = SimpleNamespace(repository=tmp_path)
    with pytest.raises(ValueError, match="整篇"):
        narration_segment_jobs.resolve(jobs, {"voiceId": VOICE, "segment": {}})
    with pytest.raises(ValueError, match="固定"):
        narration_jobs.paid_gate(jobs, {"voiceId": "piper:../../other"})
    with pytest.raises(ValueError):
        narration_jobs.paid_gate(jobs, {"voiceId": VOICE})
    assert not (tmp_path / "artifacts").exists()


@pytest.mark.skipif(sys.platform != "linux", reason="Linux-only voice")
def test_missing_partial_or_linked_pilot_never_invokes_a_fallback(tmp_path):
    assert not piper.configured(tmp_path)
    folder = tmp_path / ".tools/piper/venv/bin"
    folder.mkdir(parents=True)
    (folder / "python").symlink_to(sys.executable)
    with pytest.raises(AppError) as caught:
        narration_jobs.voices(tmp_path)
    assert caught.value.code == "narration.piper_unavailable"
    assert not (tmp_path / "artifacts").exists()


@pytest.mark.parametrize(
    "fault", ["pin", "audio", "missing", "identity", "engine", "zero", "caption"]
)
def test_saved_pilot_checks_model_receipt_and_measured_boundaries(tmp_path, monkeypatch, fault):
    async def fake(repository, parts, wav, context):
        assert parts == ["开场。\n", "收尾！"]
        with wave.open(str(wav), "wb") as w:
            w.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
            w.writeframes(b"\x00\x01" * 3200)
        return [2000, 6400]

    monkeypatch.setattr(piper, "synthesize", fake)
    saved = asyncio.run(
        assets.synthesize_piper_narration(
            tmp_path,
            NarrationRequest("request", PROJECT, TEXT, VOICE),
            tmp_path / "result",
            CancellationContext("job", 30),
        )
    )
    assert [(span.start_sample, span.end_sample) for span in saved.caption_spans] == [
        (0, 1000),
        (1000, 3200),
    ]
    assert assets.read_narration_artifact(saved.directory, saved.receipt_sha256) == saved
    receipt = json.loads(saved.receipt_path.read_bytes())
    assert receipt["licenseStatus"] == "unknown" and receipt["piper"] == piper.PIN
    if fault == "pin":
        receipt["piper"]["modelSha256"] = "a" * 64
    elif fault == "audio":
        receipt["audio"]["sampleCount"] -= 1
    elif fault == "missing":
        receipt.pop("captionSpans")
    elif fault == "identity":
        receipt["voice"]["voiceId"] = "other"
    elif fault == "engine":
        receipt["engine"] = "windows-sapi"
    elif fault == "zero":
        receipt["captionSpans"][0]["endSample"] = 0
    else:
        receipt["captionSpans"][-1]["endSample"] -= 1
    saved.receipt_path.write_text(json.dumps(receipt))
    with pytest.raises(ValueError):
        assets.read_narration_artifact(saved.directory)


def test_local_cancellation_discards_partial_result(tmp_path, monkeypatch):
    async def interrupted(repository, parts, wav, context):
        wav.write_bytes(b"unfinished")
        context.cancelled.set()
        context.check_cancelled()

    monkeypatch.setattr(piper, "synthesize", interrupted)
    with pytest.raises(asyncio.CancelledError):
        asyncio.run(
            assets.synthesize_piper_narration(
                tmp_path,
                NarrationRequest("r", PROJECT, TEXT, VOICE),
                tmp_path / "result",
                CancellationContext("job", 30),
            )
        )
    assert not (tmp_path / "result").exists()


@pytest.mark.skipif(
    sys.platform != "linux" or not (ROOT / ".tools/piper").is_dir(),
    reason="Requires an already provisioned internal Piper pilot",
)
def test_native_piper_narration_http_timing_and_offline_reopen(tmp_path, monkeypatch):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    project = tmp_path / PROJECT
    project.mkdir(parents=True)
    (project / "timeline.sqlite3").touch()
    for path in (".tools/piper", ".cache/models/piper/" + piper.NAME):
        shutil.copytree(ROOT / path, tmp_path / path, symlinks=True)
    with workspace(tmp_path) as base:
        listing = http_json(base, "/api/creation/voices")
        assert listing["defaultVoiceId"] == VOICE and listing["voices"][0]["paid"] is False
        request = {"requestId": uuid4().hex, "text": TEXT, "projectId": PROJECT, "voiceId": VOICE}
        job = http_json(base, "/api/creation/narrations", request)
        state = wait_job(base, job["jobId"], timeout=60)
        assert state["status"] == "completed", state
        asset = state["narrationAsset"]
        assert asset["captionCueCount"] == 2 and asset["licenseStatus"] == "unknown"
        url = f"/api/creation/jobs/{job['jobId']}/narration-timing?" + urlencode(
            {"project": PROJECT, "receipt": asset["receiptSha256"]}
        )
        clock = http_json(base, url)
        assert clock["sampleRate"] == 22050
        left, right = clock["spans"]
        assert (
            left["startSample"]
            == 0
            < left["endSample"]
            == right["startSample"]
            < right["endSample"]
            == asset["sampleCount"]
        )
        assert left["text"] + right["text"] == TEXT
        assert http_json(base, "/api/creation/narrations", request)["jobId"] == job["jobId"]
    interpreter, packages, _ = piper.installation(tmp_path)
    assert interpreter == Path(sys.executable)
    (packages / "unexpected.py").write_text("pass")
    with pytest.raises(AppError) as caught:
        narration_jobs.voices(tmp_path)
    assert caught.value.code == "narration.piper_unavailable"
    (tmp_path / ".tools/piper").rename(tmp_path / "removed")
    with workspace(tmp_path) as base:
        assert http_json(base, url) == clock
    assert not (tmp_path / "artifacts/billing").exists()
