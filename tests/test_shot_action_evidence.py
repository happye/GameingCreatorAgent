import runpy
from pathlib import Path

m = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts/compare-shot-action-evidence.py")
)


def test_unwitnessed_adjacent_action_does_not_certify_clip():
    events = [
        dict(witness=True, facts=["角色在平台前等待"]),
        dict(witness=False, facts=["角色跳跃"]),
    ]
    assert m["evaluate"]("玩家跳跃", events) == {"overlap": "matched", "witness": "hold"}


def test_title_and_explicit_negation_have_distinct_effects():
    assert m["check"]("《无限暖暖》中的跳跃", ["未观察到跳跃"]) == "hold"
    assert m["check"]("不要跳跃", ["未观察到跳跃"]) == "skip"
    assert m["check"]("战斗和跳跃", ["角色跳跃"]) == "partial"
    assert m["check"]("角色跳跃", ["角色跳跃"]) == "matched"
