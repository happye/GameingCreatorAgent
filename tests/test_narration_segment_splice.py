import asyncio
import json
import wave
from types import SimpleNamespace

import pytest

from gamingcreator.application.narration import LocalVoice, NarrationCaptionSpan, NarrationRequest
from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.errors import AppError
from gamingcreator.infrastructure import sapi_narration as sapi

VOICE = LocalVoice("fixture", "Fixture voice", "804")


def _frames(values):
    return b"".join(value.to_bytes(2, "little", signed=True) for value in values)


def _asset(tmp_path, name, values, parts, end_samples, *, rate=22050):
    directory = tmp_path / name
    directory.mkdir()
    with wave.open(str(directory / "narration.wav"), "wb") as wav:
        wav.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(_frames(values))
    return sapi._seal(
        directory,
        NarrationRequest(name, "project", "".join(parts), VOICE.voice_id),
        VOICE,
        VOICE.engine,
        CancellationContext(name, 5),
        list(parts),
        [end * 2 for end in end_samples],
    )


def _splice(tmp_path, base, replacement, *, start=3, end=8, context=None, name="output"):
    return sapi.splice_local_narration(
        tmp_path / name,
        NarrationRequest(
            "revision", "project", replacement.text_path.read_text("utf-8"), VOICE.voice_id
        ),
        base,
        replacement,
        start,
        end,
        context or CancellationContext("result", 5),
        {
            "parentJobId": "parent",
            "planId": "plan",
            "clipId": "clip",
            "expectedParentReceiptSha256": "a" * 64,
            "baseAssetJobId": "base",
            "baseReceiptSha256": base.receipt_sha256,
            "startSample": start,
            "endSample": end,
        },
    )


@pytest.fixture
def base(tmp_path):
    return _asset(tmp_path, "base", range(1, 13), ("甲。", "乙。", "丙。"), (3, 8, 12))


def test_splice_preserves_outside_pcm_and_cue_clock(tmp_path, base):
    replacement = _asset(tmp_path, "spoken", (-20, -30, -40), ("新。", "再。"), (1, 3))
    original = {path.name: path.read_bytes() for path in base.directory.iterdir()}
    result = _splice(tmp_path, base, replacement)

    with wave.open(str(result.wav_path), "rb") as wav:
        assert wav.getnframes() == 12
        assert wav.readframes(12) == _frames((1, 2, 3, -20, -30, -40, 0, 0, 9, 10, 11, 12))
    assert result.caption_spans == (
        NarrationCaptionSpan(0, 3, "甲。"),
        NarrationCaptionSpan(3, 4, "新。"),
        NarrationCaptionSpan(4, 6, "再。"),
        NarrationCaptionSpan(8, 12, "丙。"),
    )
    assert result.text_path.read_text("utf-8") == "甲。新。再。丙。"
    assert sapi.expected_merged_narration_text(base, "新。再。", 3, 8) == "甲。新。再。丙。"
    assert sapi.read_narration_artifact(result.directory, result.receipt_sha256) == result
    assert {path.name: path.read_bytes() for path in base.directory.iterdir()} == original
    receipt = json.loads(result.receipt_path.read_text("utf-8"))
    assert receipt["schemaVersion"] == "creation-narration-receipt-v2"
    assert receipt["splice"]["baseReceiptSha256"] == base.receipt_sha256
    assert receipt["splice"]["replacementReceiptSha256"] == replacement.receipt_sha256

    next_result = _splice(tmp_path, result, replacement, start=3, end=7, name="next")
    assert next_result.caption_spans == result.caption_spans


def test_splice_checks_disk_reserve_before_writing(tmp_path, base, monkeypatch):
    replacement = _asset(tmp_path, "spoken", (-20,), ("新。",), (1,))
    monkeypatch.setattr(sapi.shutil, "disk_usage", lambda _: SimpleNamespace(free=20))
    with pytest.raises(AppError) as failure:
        _splice(tmp_path, base, replacement, start=25, end=30)
    assert failure.value.code == "media.disk_space"
    assert not (tmp_path / "output").exists()


@pytest.mark.parametrize(
    ("start", "end", "pcm", "spans"),
    [
        (
            -5,
            -2,
            (-20, 0, 0, 0, 0, *range(1, 13)),
            ((0, 1, "新。"), (5, 8, "甲。"), (8, 13, "乙。"), (13, 17, "丙。")),
        ),
        (
            14,
            17,
            (*range(1, 13), 0, 0, -20, 0, 0),
            ((0, 3, "甲。"), (3, 8, "乙。"), (8, 12, "丙。"), (14, 15, "新。")),
        ),
    ],
)
def test_splice_adds_speech_beyond_the_base_pcm_clock(tmp_path, base, start, end, pcm, spans):
    replacement = _asset(tmp_path, "spoken", (-20,), ("新。",), (1,))
    original_pcm = base.wav_path.read_bytes()
    result = _splice(tmp_path, base, replacement, start=start, end=end)

    with wave.open(str(result.wav_path), "rb") as wav:
        assert wav.getnframes() == len(pcm)
        assert wav.readframes(len(pcm)) == _frames(pcm)
    assert result.caption_spans == tuple(NarrationCaptionSpan(*span) for span in spans)
    assert sapi.expected_merged_narration_text(base, "新。", start, end) == "".join(
        text for _, _, text in spans
    )
    assert sapi.read_narration_artifact(result.directory, result.receipt_sha256) == result
    assert base.wav_path.read_bytes() == original_pcm


@pytest.mark.parametrize(
    ("start", "end", "sample_count", "rate", "error"),
    [
        (4, 8, 1, 22050, "crosses"),
        (3, 8, 6, 22050, "does not fit"),
        (3, 8, 1, 16000, "matching local voices and PCM formats"),
        (True, 8, 1, 22050, "valid sample interval"),
    ],
)
def test_splice_refuses_invalid_input_without_output(
    tmp_path, base, start, end, sample_count, rate, error
):
    replacement = _asset(
        tmp_path, "spoken", [-1] * sample_count, ("新。",), (sample_count,), rate=rate
    )
    with pytest.raises(ValueError, match=error):
        _splice(tmp_path, base, replacement, start=start, end=end)
    assert not (tmp_path / "output").exists()


def test_cancelled_copy_cleans_own_output(tmp_path, base, monkeypatch):
    replacement = _asset(tmp_path, "spoken", (-20,), ("新。",), (1,))
    context = CancellationContext("cancel", 5)
    copy_frames = sapi._copy_frames

    def cancel_during_copy(source, output, count, call_context):
        context.cancelled.set()
        copy_frames(source, output, count, call_context)

    monkeypatch.setattr(sapi, "_copy_frames", cancel_during_copy)
    with pytest.raises(asyncio.CancelledError):
        _splice(tmp_path, base, replacement, context=context)
    assert not (tmp_path / "output").exists()
    assert sapi.read_narration_artifact(base.directory, base.receipt_sha256) == base


@pytest.mark.parametrize("mutation", ["overlap", "v1_span", "unbound_receipt", "extra_field"])
def test_v2_rejects_invalid_receipt_shape(tmp_path, base, mutation):
    replacement = _asset(tmp_path, "spoken", (-20,), ("新。",), (1,))
    result = _splice(tmp_path, base, replacement)
    receipt = json.loads(result.receipt_path.read_text("utf-8"))
    if mutation == "overlap":
        receipt["captionSpans"][1]["startSample"] = 2
    elif mutation == "v1_span":
        del receipt["captionSpans"][0]["startSample"]
    elif mutation == "unbound_receipt":
        del receipt["splice"]["baseReceiptSha256"]
    else:
        receipt["legacy"] = True
    result.receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    with pytest.raises(ValueError):
        sapi.read_narration_artifact(result.directory)
