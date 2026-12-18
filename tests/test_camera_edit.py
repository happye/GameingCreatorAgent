import pytest

from gamingcreator.application.creation_editing import build_revision
from gamingcreator.domain.camera import Camera


def test_local_camera_effect_survives_reopen_and_undo() -> None:
    original = {
        "schemaVersion": "edit-decision-v1",
        "fpsNumerator": 30,
        "fpsDenominator": 1,
        "segments": [{"startUs": 0, "endUs": 2000000, "outputStartFrame": 0, "outputFrames": 60}],
    }
    from gamingcreator.application.creation_editing import editable_clips

    sha = "a" * 64
    row = editable_clips(original, sha)[0]
    clip = dict(
        clipId=row["clipId"],
        startUs=0,
        endUs=2000000,
        speed=dict(numerator=1, denominator=1),
        transitionIn=dict(type="cut", frames=0),
    )
    camera = dict(kind="push", start=4, end=55, x=32, y=50, size=25)
    saved = build_revision(original, sha, [dict(clip, camera=camera)])
    assert editable_clips(saved, sha)[0]["camera"] == camera
    with pytest.raises(ValueError):
        build_revision(saved, sha, [dict(clip, endUs=1000000)])
    restored = build_revision(saved, sha, [dict(clip, camera=None)])
    assert "camera" not in restored["segments"][0]
    with pytest.raises(ValueError):
        Camera.read(dict(camera, x=101), 60)
