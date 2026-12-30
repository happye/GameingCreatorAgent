import runpy
from pathlib import Path

p = Path(__file__).parents[1] / "scripts"
m = runpy.run_path(str(p / "score-shot-subtitle-exports.py"))
groups = runpy.run_path(str(p / "check-shot-subtitle-strips.py"))["regions"]


def word(x, y=510, text="买"):
    return dict(x=x, y=y, width=15, height=12, text=text)


def test_nearby_text_in_burned_caption_is_not_original():
    assert m["same"](word(40), word(44))
    assert not m["same"](word(40), word(45))
    assert not m["same"](word(40), word(40, 450))
    assert not m["same"](word(40), word(40, text="卖"))


def test_only_eligible_words_from_original_lower_region():
    chars = [word(5, 100), word(10), word(15, text="。")]
    row = dict(readings={"zh-Hans-CN": [dict(text="购买。", words=chars)]})
    assert list(m["eligible"](row)) == [chars[1]]


def test_nearby_words_share_only_one_line():
    out = groups([word(55), word(10), word(20, 450), word(160)])
    assert out[0] == dict(box=[10, 510, 70, 522], ids=[1, 0])
    assert len(out) == 3
