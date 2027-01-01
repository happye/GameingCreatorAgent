import runpy
from pathlib import Path

assess = runpy.run_path(
    str(Path(__file__).parents[1] / "scripts/review-shot-pickup-transitions.py")
)["assess"]


def sample(n):
    return [
        dict(frame=i, score=1, name=i == 0, left="64" if i else "", right="65" if i else "")
        for i in range(n)
    ]


def test_mixed_and_adjacent_frames_cannot_complete_a_pickup():
    rows = sample(10)
    for x in rows[1:4]:
        x.update(left="", right="")
    rows[5]["name"] = True
    left, right = assess(
        rows,
        dict(start=[0, 4], frames=10, length=6, overlap=2),
        [dict(expected="计数从64变成65")] * 2,
    )
    assert not left["matches"] and not right["matches"]
    assert left["numbers"] == [] and right["numbers"] == [6, 7, 8, 9]


def test_consecutive_not_total_and_no_conflict():
    rows = sample(21)

    def result():
        return assess(
            rows,
            dict(start=[0], frames=21, length=21, overlap=0),
            [dict(expected="计数从64变成65")],
        )[0]

    rows[18]["right"] = ""
    assert not result()["eligible"] and result()["numberRun"] == 17
    rows[18]["right"] = "65"
    rows[19]["right"] = ""
    assert result()["eligible"] and result()["numberRun"] == 18
    rows[20].update(left="65", right="66")
    assert result()["conflicts"] == [20] and not result()["eligible"]
