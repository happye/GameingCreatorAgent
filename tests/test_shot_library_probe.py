import runpy
from pathlib import Path

import pytest

probe = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/probe-shot-library.py"))


def test_boundary_comes_from_actual_window():
    rows = [{"startUs": i} for i in [1234, 3720123, 7001000]]
    times = probe["marks"](
        10000000, [{"windows": rows, "originSeconds": {"numerator": 0, "denominator": 1}}]
    )
    assert times == dict(start=0, middle=5000000, tail=9500000, before=3620123, after=3820123)
    assert "after" not in probe["marks"](10000000, [])


def test_no_reuse_after_changed_coverage_or_corruption(tmp_path):
    path = tmp_path / "probe.json"
    key = ["v1", "source", "coverage"]
    probe["save"](path, {"key": key})
    assert probe["restore"](path, key) == {"key": key}
    with pytest.raises(ValueError, match="wrong source"):
        probe["restore"](path, key[:2] + ["updated"])
    path.write_bytes(b"{}")
    with pytest.raises(ValueError, match="digest"):
        probe["restore"](path, key)


def test_window_uses_media_origin_relative_to_video_start():
    from fractions import Fraction

    cov = dict(
        windows=[{"startUs": 0}, {"startUs": 4000000}],
        originSeconds=dict(numerator=223, denominator=11025),
    )
    targets = probe["marks"](10000000, [cov], Fraction(6000, 90000))
    assert targets["before"] == 3853560
    assert targets["after"] == 4053560
