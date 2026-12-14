"""The editable points and detector recipes are distinct from rendered dynamics."""

import json

import pytest

from gamingcreator.application.timeline_automation import audio_automation
from gamingcreator.domain.creation_audio import AudioMix, BgmSelection, GainPoint, envelope_db
from gamingcreator.domain.creation_narration import NarrationSelection

MUSIC = BgmSelection("1" * 32, "2" * 64, -14)
VOICE = NarrationSelection("3" * 32, "4" * 64, 21, -6, "narration-v1")
REFERENCE = {"file": "mix-reference.wav", "sha256": "5" * 64, "renderReceiptSha256": "6" * 64}
PARAMETERS = {"threshold": 0.015, "ratio": 12, "attackMs": 10, "releaseMs": 200}
POLICY = {
    "version": "creation-audio-mix-v1",
    "ducking": "source-v1",
    "duckingDetector": "raw-source-rms",
    "compressor": PARAMETERS,
}


@pytest.mark.parametrize("include_music", [True, False])
def test_envelope_roundtrip_preserves_two_stages_and_reference(include_music):
    mix = AudioMix(MUSIC, -3.25, "source-v1", (GainPoint(8, -10), GainPoint(64, -1.75)))
    second = {
        "version": "creation-narration-mix-v1",
        "ducking": "narration-v1",
        "duckingDetector": "raw-narration-rms",
        "compressor": {**PARAMETERS, "attackMs": 15},
        "extra": "not exported",
    }
    document = audio_automation(
        mix,
        VOICE,
        {**REFERENCE, "mixPolicy": POLICY, "narrationMixPolicy": second},
        fps=30,
        frames=270,
        include_music=include_music,
    )
    raw = json.dumps(document, allow_nan=False)
    assert "not exported" not in raw and VOICE.asset_job_id not in raw
    data = json.loads(raw)
    assert data["clock"] == {
        "origin": "output-frame-zero",
        "fpsNumerator": 30,
        "fpsDenominator": 1,
        "frames": 270,
    }
    assert data["sourceEnvelope"]["interpolation"] == "linear-in-db"
    assert data["sourceEnvelope"]["outsidePoints"] == "hold-nearest-endpoint"
    recovered = tuple(
        GainPoint(point["frame"], point["gainDb"]) for point in data["sourceEnvelope"]["points"]
    )
    assert recovered == mix.source_envelope
    assert [envelope_db(recovered, frame) for frame in (0, 8, 36, 64, 269)] == [
        -10,
        -10,
        -5.875,
        -1.75,
        -1.75,
    ]
    assert data["staticGainsDb"] == {"source": -3.25, "music": -14, "narration": -6}
    assert data["narrationStartFrame"] == 21
    assert data["dryMusicIncluded"] is include_music
    assert data["sidechains"] == [
        {
            "mode": "source-v1",
            "target": "music",
            "detector": "raw-source-rms",
            "compressor": PARAMETERS,
        },
        {
            "mode": "narration-v1",
            "target": "bed",
            "detector": "raw-narration-rms",
            "compressor": second["compressor"],
        },
    ]
    assert not data["omissions"]
    assert data["nativeAutomationExported"] is data["measuredDuckingCurve"] is False
    assert data["referenceMix"]["doNotReapply"] is True


@pytest.mark.parametrize(
    "change",
    [
        {"version": "future"},
        {"ducking": "off"},
        {"duckingDetector": "unknown"},
        {"compressor": None},
        {"compressor": {**PARAMETERS, "ratio": True}},
        {"compressor": {**PARAMETERS, "attackMs": float("nan")}},
        {"compressor": {**PARAMETERS, "threshold": -1}},
        {"compressor": {**PARAMETERS, "futureMode": 2}},
    ],
)
def test_unavailable_or_mismatched_policy_never_guesses_dynamic_controls(change):
    record = audio_automation(
        AudioMix(MUSIC, -4, "source-v1"),
        VOICE,
        {**REFERENCE, "mixPolicy": {**POLICY, **change}},
        fps=30,
        frames=270,
        include_music=True,
    )
    assert record["sourceEnvelope"] is None
    assert record["sidechains"] == []
    assert record["omissions"] == [
        {"mode": mode, "reason": "missing-or-unsupported-render-policy"}
        for mode in ("source-v1", "narration-v1")
    ]
    json.dumps(record, allow_nan=False)


def test_static_only_omitted_and_source_without_music_has_no_target():
    args = {"fps": 30, "frames": 270, "include_music": True}
    assert audio_automation(AudioMix(MUSIC, -9), None, REFERENCE, **args) is None
    record = audio_automation(AudioMix(ducking="source-v1"), None, REFERENCE, **args)
    assert record["sidechains"] == []
    assert record["dryMusicIncluded"] is False
    assert record["omissions"] == [{"mode": "source-v1", "reason": "no-music-target"}]
