import runpy
from pathlib import Path

import pytest

study = runpy.run_path(
    str(Path(__file__).resolve().parents[1] / "scripts/compare-shot-negation.py")
)


@pytest.mark.parametrize("action", ["跳跃", "战斗", "攻击"])
def test_distinguish_title_and_incidental_negation_from_exclusion(action):
    flag = study["Scoped"]("local").search
    for q in ["《无限暖暖》中的", "无意中触发", "高低不平的地面上"]:
        assert not flag(q + action)
    assert not flag(action + "带来意想不到的收获")
    assert not flag(action + "，玩家不会感到枯燥")
    for q in ["《无限暖暖》中不要", "玩家无法", "避免", "没有", "不要无意中"]:
        assert flag(q + action)
    assert flag(action + "，这种画面不选")
    assert flag(action + "，不会感到枯燥但不选")
    assert flag("不" + action + "，只拍走路")


def test_keep_unrelated_queries_and_unrecognized_negation():
    flag = study["Scoped"]("local").search
    assert flag("《无限暖暖》的衣柜")
    assert flag("跳跃，我不喜欢这一段")
    assert flag("跳跃，意想不到但不要战斗")
