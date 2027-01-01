import runpy
from pathlib import Path

supports = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "score-shot-award-pairs.py"))[
    "supports"
]


def test_same_object_and_order_are_needed():
    record = "物品提示“星砂”，随后计数从7变成8。"
    assert supports("获得星砂，计数从7变成8", record)
    assert not supports("获得星尘，计数从7变成8", record)
    assert not supports("星砂计数从8变成7", record)
    assert not supports("星砂计数从7变成9", record)


def test_does_not_add_an_unseen_condition_or_negate_receipt():
    record = "物品提示“星砂”，随后计数从7变成8。"
    assert not supports("按胜负获得星砂，计数从7变成8", record)
    assert not supports("没有获得星砂，计数从7变成8", record)
    assert not supports("获得星砂，计数从7变成8", "物品提示“星砂”，随后计数模糊。")
