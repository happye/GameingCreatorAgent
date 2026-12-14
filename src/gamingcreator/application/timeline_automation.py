"""Portable output-clock automation notes for a verified reference mix, not NLE effects."""

from collections.abc import Mapping
from math import isfinite
from typing import Any

from gamingcreator.domain.creation_audio import AudioMix
from gamingcreator.domain.creation_narration import NarrationSelection

SCHEMA = "gamingcreator-mix-automation-v1"
_FIELDS = ("threshold", "ratio", "attackMs", "releaseMs")


def _compressor(policy: object, version: str, mode: str, detector: str) -> dict[str, float] | None:
    # Older renders may have no policy, or one with a different topology.
    # Never fill in current defaults or copy arbitrary additional receipt fields.
    if not isinstance(policy, dict) or (
        policy.get("version"),
        policy.get("ducking"),
        policy.get("duckingDetector"),
    ) != (version, mode, detector):
        return None
    params = policy.get("compressor")
    if not isinstance(params, dict) or set(params) != set(_FIELDS):
        return None
    for key in _FIELDS:
        value = params[key]
        if (
            type(value) not in (float, int)
            or value <= 0
            or (isinstance(value, float) and not isfinite(value))
        ):
            return None
    return {key: params[key] for key in _FIELDS}


def audio_automation(
    mix: AudioMix,
    narration: NarrationSelection | None,
    reference: Mapping[str, object],
    *,
    fps: int,
    frames: int,
    include_music: bool,
) -> dict[str, Any] | None:
    """Record the saved dB offsets and ordered sidechain recipes; WAV is authoritative."""
    if (
        not mix.source_envelope
        and mix.ducking == "off"
        and (narration is None or narration.ducking == "off")
    ):
        return None

    sidechains: list[dict[str, object]] = []
    omissions: list[dict[str, str]] = []

    def stage(target: str, policy: object, version: str, mode: str, detector: str) -> None:
        compressor = _compressor(policy, version, mode, detector)
        if compressor is None:
            omissions.append({"mode": mode, "reason": "missing-or-unsupported-render-policy"})
            return
        sidechains.append(
            {
                "mode": mode,
                "target": target,
                "detector": detector,
                "compressor": compressor,
            }
        )

    if mix.ducking == "source-v1":
        if mix.bgm is None:
            omissions.append({"mode": mix.ducking, "reason": "no-music-target"})
        else:
            stage(
                "music",
                reference.get("mixPolicy"),
                "creation-audio-mix-v1",
                mix.ducking,
                "raw-source-rms",
            )
    if narration and narration.ducking == "narration-v1":
        stage(
            "bed",
            reference.get("narrationMixPolicy"),
            "creation-narration-mix-v1",
            narration.ducking,
            "raw-narration-rms",
        )

    return {
        "schemaVersion": SCHEMA,
        "renderReceiptSha256": reference["renderReceiptSha256"],
        "clock": {
            "origin": "output-frame-zero",
            "fpsNumerator": fps,
            "fpsDenominator": 1,
            "frames": frames,
        },
        "staticGainsDb": {
            "source": mix.source_gain_db,
            "music": mix.bgm.gain_db if mix.bgm else None,
            "narration": narration.gain_db if narration else None,
        },
        "narrationStartFrame": narration.start_frame if narration else None,
        "sourceEnvelope": {
            "points": mix.to_json()["sourceEnvelope"],
            "gainDb": "offset-from-static-source-gain",
            "interpolation": "linear-in-db",
            "outsidePoints": "hold-nearest-endpoint",
        }
        if mix.source_envelope
        else None,
        "dryMusicIncluded": mix.bgm is not None and include_music,
        "sidechains": sidechains,
        "omissions": omissions,
        "nativeAutomationExported": False,
        "measuredDuckingCurve": False,
        "referenceMix": {
            "file": reference["file"],
            "sha256": reference["sha256"],
            "doNotReapply": True,
        },
    }
