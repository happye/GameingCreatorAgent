import runpy
from pathlib import Path

replay = runpy.run_path(str(Path(__file__).resolve().parents[1] / "scripts/compare-shot-recall.py"))


def test_parts_preserve_constraints_and_group_results():
    split = replay["semantic_parts"]
    assert split("你可以学习园艺、培养自己的烹饪技术") == ["学习园艺", "培养自己的烹饪技术"]
    assert split("钻进岩缝获得奇想星") == ["钻进岩缝", "获得奇想星"]
    for query in ("不要自拍、去钓鱼", "首次收竿、获得道具", "没有钓鱼的角色"):
        assert split(query) == replay["parts"](query) == [query]


def test_fusion_votes_per_event_and_limits_results():
    hits = [{"key": str(i)} for i in range(12)]
    results = replay["merge"]([hits[:10], hits[9:]])
    assert results[0] == hits[9]
    assert len({h["key"] for h in results}) == len(results) == 10
