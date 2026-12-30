import runpy
from pathlib import Path

import pytest

s = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/compare-shot-relations.py"))


def grade(q, *facts):
    return s["assess"](q, [dict(facts=facts, witness=True)])[0]["missing"]


def test_actor_is_not_an_enemy_and_jump_has_a_direction():
    q = "高低差平台跳跃"
    assert grade(q, "粉发角色戴帽，沿方块平台跳跃上升")["fact"] == []
    assert grade(q, "角色站在平台，敌人向上跳跃")["fact"]
    assert grade(q, "角色在平台跳跃")["fact"] == ["方向"]
    assert grade(q, "角色在上方平台向下跳跃")["fact"]
    assert grade(q, "角色先离开平台", "向上跳跃")["fact"]


def test_wall_is_required_and_must_be_tied_to_movement():
    q = "立面奔跑"
    assert grade(q, "角色沿着墙面奔跑")["fact"] == []
    assert grade(q, "角色在红色地毯上移动，背景出现墙面")["fact"]
    assert grade(q, "角色沿着墙面奔跑失败")["fact"]
    assert grade(q, "角色在墙面旁站立", "画面中有人奔跑")["fact"]


@pytest.mark.parametrize(
    "fact", ["敌人攻击角色", "角色被敌人攻击", "角色没有攻击敌人", "角色只是在瞄准敌人"]
)
def test_reverse_or_uncertain_attack_never_matches(fact):
    assert grade("攻击敌人", fact)["fact"]


def test_attack_does_not_prove_throwing_a_specific_object():
    assert not grade("攻击敌人", "敌人被角色击中")["fact"]
    assert not grade("攻击敌人", "角色向敌人开火")["fact"]
    assert grade("净化球攻击敌人", "角色射击敌人")["fact"] == ["手段"]
    assert grade("消除敌人的子弹", "角色向敌人发射子弹")["fact"]


def test_earn_is_separate_from_an_icon_and_order_matters():
    assert grade("跳跃即可获得道具", "角色获得奖励后跳跃")["fact"]
    assert grade("探索奖励", "最终帧出现拾取提示文字")["fact"] == ["对象"]
    assert grade("收集奇想星", "画面显示获得奇想星")["fact"] == []
    assert grade("收集奇想星", "画面未显示获得奇想星")["fact"]
