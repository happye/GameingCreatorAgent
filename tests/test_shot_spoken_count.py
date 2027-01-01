import runpy
from pathlib import Path

scope = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "shot-count-scope.py"))["scoped"]


def test_change_total_and_positive_increment_are_distinct():
    assert scope("咱们又多了一颗奇想星。") == "any"
    assert scope("获得奇想星，计数从六十四变成六十五。") == "65"
    assert scope("拾取一颗奇想星，总数到６６了。") == "66"
    assert not scope("我拿了六十五颗奇想星。")
    assert not scope("奇想星从65颗涨到67颗了。")
    assert not scope("奇想星从65颗掉回64颗了。")


def test_counting_scope_and_unverified_conditions_are_rejected():
    assert not scope("今天的第六十五颗奇想星，到手！")
    assert not scope("本局拿到的第六十五颗奇想星。")
    assert not scope("捡完这颗奇想星，隐藏关就开了。")
    assert not scope("这颗奇想星没拿到。")
    assert not scope("好，又拿到一枚金币。")
    assert scope("拾取一颗奇想星，一共六十五颗。") == "65"
