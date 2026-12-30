import runpy
from pathlib import Path

import pytest

q = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "audit-shot-quantities.py"))
claims = q["claims"]
audit = q["audit"]


@pytest.mark.parametrize(
    "text",
    [
        "第二人生",
        "没有完全相同的两个角色",
        "上百套服装",
        "第五代作品",
        "2023年",
        "7月17日",
        "二次元",
        "一个阶段",
    ],
)
def test_not_explicit_count(text):
    assert not claims(text)


@pytest.mark.parametrize(
    ("query", "quote", "grade"),
    [
        ("三格血", "３ 格 血", 3),
        ("三格血", "显示三格体力", 2),
        ("三格血", "三名敌人", 1),
        ("三格血", "三十格血", 0),
        ("三格血", "没有三格血", 0),
        ("三格血", "疑似三格血", 0),
        ("三格血", "至少三格血", 0),
        ("两个章节", "2个角色。章节", 2),
        ("12人的小镇", "十二人", 3),
        ("六个的部位", "f6中角色再次聚集", 0),
        ("一格血", "同一位角色", 0),
        ("两个章节", "画面中两个章节", 3),
    ],
)
def test_object_binding(query, quote, grade):
    (req,) = claims(query)
    assert audit(req, [quote])["level"] == grade


def test_multiple_counts_stay_separate():
    assert [x["value"] for x in claims("一格血，三格血的钱袋怪")] == [1, 3]
