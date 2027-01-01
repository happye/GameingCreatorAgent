import runpy
from pathlib import Path

s = runpy.run_path(str(Path(__file__).parents[1] / "scripts" / "check-shot-count-availability.py"))


def test_lucky_first_choice_is_not_robust_to_missing_target():
    def response(v, decision="any"):
        return {"test": dict(decision=decision, value=v)}

    initial = [response("65"), response("65"), response(None)]
    groups = {
        "prefer66": [response("66"), response("66"), response(None)],
        "only65": initial,
        "only66": [response("66"), response("66"), response(None)],
    }
    stats = s["evaluate"](["65", "any", "no"], initial, groups)["test"]
    assert stats["flips"] == stats["robust"] == stats["absentWrong"] == 1
    assert stats["negativeAny"] == 0


def test_targeted_pick_is_safe_only_if_missing_value_is_rejected():
    hit = {"test": dict(decision="66", value="66")}
    missing = {"test": dict(decision="66", value=None)}
    stats = s["evaluate"](["66"], [hit], dict(prefer66=[hit], only65=[missing], only66=[hit]))[
        "test"
    ]
    assert stats["robust"] == stats["decisionHit"] == stats["absentRejected"] == 1
    assert not stats["absentWrong"]
