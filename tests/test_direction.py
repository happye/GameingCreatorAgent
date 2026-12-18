import pytest

from gamingcreator.application.direction import Direction


def test_director_keeps_locks_and_does_not_guess_missing_sources() -> None:
    snapshot = Direction.create(
        dict(
            mode="攻略",
            script="等它回头。",
            lockedLines=["等它回头。"],
            instruction="",
            events=[[1, 1, 1000, 2000, "鸭子游过"]],
        )
    )
    shot = dict(event=None, role="步骤", line="等它回头。", why="未见回头动作")
    plan = dict(title="拍鸭子", direction="等待", shots=[shot])
    assert snapshot.validate(plan)["shots"][0]["event"] is None
    indexed = dict(plan, shots={"1": dict(event=1, role="铺垫", why="鸭子游过")})
    assert snapshot.validate(indexed)["shots"][0]["line"] == "等它回头。"
    with pytest.raises(ValueError):
        snapshot.validate(dict(indexed, shots={"2": indexed["shots"]["1"]}))
    for change in (dict(event=2), dict(event=True), dict(line="它回头了。")):
        with pytest.raises(ValueError):
            snapshot.validate(dict(plan, shots=[dict(shot, **change)]))
