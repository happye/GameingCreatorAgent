import runpy
from pathlib import Path

import pytest

trim = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "guard-shot-retiming.py"))["trim"]


@pytest.mark.parametrize(
    ("shift", "changes", "expected"),
    [
        (4, [2, 31, 1, 30], 1),
        (-4, [2, 31, 1, 30], 0),
        (-4, [31, 1, 28, 3], -3),
        (4, [1, 1, 1, 1], 4),
        (0, [], 0),
    ],
)
def test_stop_at_first_change_from_original_boundary(shift, changes, expected):
    assert trim(shift, changes, 28) == expected


def test_length_mismatch():
    with pytest.raises(ValueError):
        trim(3, [3, 4], 28)
