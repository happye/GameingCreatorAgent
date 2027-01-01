import runpy
from pathlib import Path

lib = runpy.run_path(str(Path(__file__).parents[1] / "scripts/replay-shot-counter-topup.py"))
NAME = {"name": True}
READ = {"name": False, "left": "64", "right": "65"}
EMPTY = {"name": False, "left": None, "right": None}


def test_name_only_looks_forward_and_counter_only_looks_back():
    visible = {0: 0.91, 2: 0.95, 3: 0.95, 50: 0.97}
    assert lib["proposal"](visible, {2: NAME}, "target") == (1, 3)
    assert lib["proposal"](visible, {2: READ}, "target") == (1, 0)
    assert lib["proposal"](visible, {2: NAME, 3: READ}, "target") is None


def test_tie_rotation_and_budget():
    for first in (0, 1):
        windows = [dict(visible={0: 0.9, 1: 0.91}, seen={0: NAME}, added=0) for _ in range(2)]
        requests = []

        def fetch(j, i, requests=requests):
            requests.append((j, i))
            return EMPTY

        result = lib["allocate"](windows, "target", 1, fetch, first)
        assert result == requests == [(first, 1)]
