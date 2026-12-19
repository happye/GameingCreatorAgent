import pytest

from gamingcreator.application.effects import Effects


def test_options_belong_to_one_shot_and_never_authorize_other_locations() -> None:
    snapshot = Effects.create({"shots": [{"options": []}, {"options": ["2.pop", "2.fadeblack"]}]})
    card = {"option": "2.pop", "why": "揭晓结果", "text": "拿到星星"}
    assert snapshot.validate({"effects": [card]})["effects"] == [
        dict(shot=2, kind="pop", why="揭晓结果", text="拿到星星")
    ]
    assert snapshot.validate({"effects": []})["effects"] == []
    split = snapshot.validate({"effects": [dict(card, option="1.push"), card]})
    assert split["blockedEffects"] and [e["shot"] for e in split["effects"]] == [2]
    for choices in (
        [dict(card, option="1.pop")],
        [dict(card, option="2.box")],
        [card, dict(card, option="2.fadeblack")],
        [dict(card, text="")],
    ):
        with pytest.raises(ValueError):
            snapshot.validate({"effects": choices})


@pytest.mark.parametrize("kind", ["sticker", "sound", "insert", "fx"])
def test_supplied_asset_needs_description_and_can_only_be_chosen_once(kind):
    shots = [{"options": [f"{i}.{kind}"]} for i in (1, 2)]
    picks = [{"option": f"{i}.{kind}", "why": "角色吃惊"} for i in (1, 2)]
    snapshot = Effects.create({"shots": shots, kind: "吃惊时使用"})
    assert snapshot.validate({"effects": picks[:1]})["effects"][0]["kind"] == kind
    with pytest.raises(ValueError, match="表情包"):
        snapshot.validate({"effects": picks})
    with pytest.raises(ValueError, match="表情包"):
        Effects.create({"shots": shots}).validate({"effects": picks[:1]})
