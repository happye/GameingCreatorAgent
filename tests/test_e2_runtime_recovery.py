"""Offline regression tests for concurrent sends and recovery in the E2 spike."""

import importlib.util
import json
import multiprocessing
import os
import sys
from contextlib import closing
from dataclasses import replace
from pathlib import Path
from uuid import uuid4

import pytest

SPEC = importlib.util.spec_from_file_location(
    "e2_agent_runtime", Path(__file__).resolve().parents[1] / "scripts/spikes/e2_agent_runtime.py"
)
assert SPEC and SPEC.loader
e2 = importlib.util.module_from_spec(SPEC)
sys.modules[SPEC.name] = e2
SPEC.loader.exec_module(e2)

OBSERVE = {
    "tool": "vision.observe",
    "args": {"runId": "run-a", "startUs": 41_000_000, "endUs": 43_000_000, "frames": 12},
}
REQUEST = "把第2个镜头换成同一场战斗里打出暴击的画面并慢放"
TIMEOUT = 20


class RecordingVisionProvider(e2.FakeVisionProvider):
    def __init__(self, directory, while_observing=None):
        super().__init__(directory / f"remote-{os.getpid()}.json")
        self.directory = directory
        self.while_observing = while_observing

    def observe(self, effect_id, args):
        # Independent files preserve every invocation even when two callers use the same effect ID.
        with (self.directory / f"call-{uuid4()}").open("x", encoding="utf-8") as call:
            call.write(effect_id)
        if self.while_observing is not None:
            self.while_observing()
        return super().observe(effect_id, args)


@pytest.fixture
def setup_runtime(tmp_path):
    store = e2.Store(tmp_path / "runtime.sqlite")
    with closing(store.db):
        store.tx("INSERT INTO project VALUES(?,?,?)", "p1", "v1", json.dumps(e2.current_rows()))
        yield e2.Runtime(store, RecordingVisionProvider(tmp_path))


def _submit(runtime, request=REQUEST):
    mandate = e2.Mandate("p1", "v1", e2.TOOLS, frozenset({"run-a"}), 0.01)
    entry = runtime.submit("p1", request, mandate)
    assert entry["route"] == "agent"
    return entry["task"]


def _run_worker(directory, task, start, action):
    store = e2.Store(directory / "runtime.sqlite")
    with closing(store.db):
        runtime = e2.Runtime(store, RecordingVisionProvider(directory))
        start.wait(timeout=TIMEOUT)
        runtime.run(task, [action])


def _race(directory, first, second, second_action=OBSERVE):
    context = multiprocessing.get_context("spawn")
    start = context.Barrier(2)
    processes = []
    try:
        for task, action in ((first, OBSERVE), (second, second_action)):
            process = context.Process(target=_run_worker, args=(directory, task, start, action))
            process.start()
            processes.append(process)
        for process in processes:
            process.join(timeout=TIMEOUT)
            assert process.exitcode == 0
    finally:
        for process in processes:
            if process.is_alive():
                process.terminate()
                process.join(timeout=TIMEOUT)
            process.close()


def _calls(directory):
    return [call.read_text(encoding="utf-8") for call in directory.glob("call-*")]


def test_two_processes_resume_same_pending_vision_step(tmp_path, setup_runtime):
    runtime = setup_runtime
    task = _submit(runtime)
    runtime.crash_at = "after_intent"
    with pytest.raises(e2.Crash, match="after_intent"):
        runtime.run(task, [OBSERVE])
    assert runtime.store.one("SELECT status FROM effect WHERE task=?", task) == ("pending",)
    assert _calls(tmp_path) == []

    _race(tmp_path, task, task)

    effect = e2.key("vision.observe", task, OBSERVE["args"])
    assert _calls(tmp_path) == [effect]
    assert runtime.store.one("SELECT status FROM effect WHERE id=?", effect) == ("settled",)


def test_two_tasks_compete_for_one_work_budget(tmp_path, setup_runtime):
    runtime = setup_runtime
    first = _submit(runtime)
    second = _submit(runtime, "把第2个镜头换成同一场战斗里闪避攻击的画面并慢放")
    assert first != second

    other = {**OBSERVE, "args": {**OBSERVE["args"], "frames": 11}}
    _race(tmp_path, first, second, other)
    assert "超出上限" in runtime.store.one("SELECT question FROM attention")[0]
    calls = _calls(tmp_path)
    assert len(calls) == 1

    restarted = e2.Store(tmp_path / "runtime.sqlite")
    with closing(restarted.db):
        retry = e2.Runtime(restarted, RecordingVisionProvider(tmp_path))
        assert retry.recover() == []
        for task in (first, second):
            retry.run(task, [OBSERVE])
        assert _calls(tmp_path) == calls
        assert restarted.db.execute("SELECT status FROM effect").fetchall() == [("settled",)]


def test_recover_does_not_mark_live_send_unknown(tmp_path, setup_runtime):
    runtime = setup_runtime
    task = _submit(runtime)
    independent = e2.Store(tmp_path / "runtime.sqlite")
    with closing(independent.db):
        recovery = e2.Runtime(independent, RecordingVisionProvider(tmp_path))

        def recover_while_observing():
            assert independent.one("SELECT status FROM effect WHERE task=?", task) == ("sending",)
            assert recovery.recover() == []
            assert independent.one("SELECT status FROM effect WHERE task=?", task) == ("sending",)

        runtime.provider = RecordingVisionProvider(tmp_path, recover_while_observing)
        runtime.run(task, [OBSERVE])
        assert independent.one("SELECT status FROM effect WHERE task=?", task) == ("settled",)
        assert independent.one("SELECT 1 FROM attention WHERE task=?", task) is None
        assert len(_calls(tmp_path)) == 1


def test_cancel_during_observe_cannot_write_late_proposal(tmp_path, setup_runtime):
    runtime = setup_runtime
    task = _submit(runtime)

    def cancel_after_claim():
        assert runtime.cancel(task) == "in_flight"

    runtime.provider = RecordingVisionProvider(tmp_path, cancel_after_claim)
    rows = e2.current_rows()
    rows[1]["speed"] = {"numerator": 1, "denominator": 2}
    script = [OBSERVE, {"tool": "proposal.submit", "args": {"clips": rows}}]

    assert runtime.run(task, script) == "person/cancelled"
    assert runtime.store.one("SELECT report,proposal FROM task WHERE id=?", task) == (
        "cancelled",
        None,
    )
    assert runtime.store.one("SELECT status FROM effect WHERE task=?", task) == ("settled",)
    assert len(_calls(tmp_path)) == 1


@pytest.mark.parametrize(
    "restriction",
    [
        {"tools": frozenset(), "paid_cap_cny": 0, "mode": "observe"},
        {"paid_cap_cny": 0.001},
        {"media_scope": frozenset()},
        {"mode": "observe"},
    ],
)
def test_replacing_permission_never_reuses_an_old_intent(tmp_path, setup_runtime, restriction):
    runtime = setup_runtime
    mandate = e2.Mandate("p1", "v1", e2.TOOLS, frozenset({"run-a"}), 0.05)
    original = runtime.submit("p1", REQUEST, mandate)["task"]
    runtime.crash_at = "after_intent"
    with pytest.raises(e2.Crash):
        runtime.run(original, [OBSERVE])
    reduced = replace(mandate, **restriction)
    changed = runtime.submit("p1", REQUEST, reduced)["task"]
    assert original != changed
    assert runtime.submit("p1", REQUEST, reduced)["task"] == changed
    assert runtime.run(original, [OBSERVE]) == "person/revoked"
    runtime.run(changed, [OBSERVE])
    assert runtime.store.one("SELECT status FROM effect WHERE task=?", original) == ("cancelled",)
    assert _calls(tmp_path) == []


@pytest.mark.parametrize("point", ["after_step_intent", "after_intent", "after_settle"])
def test_restart_reuses_original_step_even_if_model_recomputes_args(tmp_path, setup_runtime, point):
    runtime = setup_runtime
    task = _submit(runtime)
    runtime.crash_at = point
    with pytest.raises(e2.Crash, match=point):
        runtime.run(task, [OBSERVE])
    fresh = e2.Store(tmp_path / "runtime.sqlite")
    with closing(fresh.db):
        replay = e2.Runtime(fresh, RecordingVisionProvider(tmp_path))
        assert replay.recover() == []
        changed = {**OBSERVE, "args": {**OBSERVE["args"], "frames": 1}}
        replay.run(task, [changed])
        assert _calls(tmp_path) == [e2.key("vision.observe", task, OBSERVE["args"])]
        step, result = fresh.one("SELECT action, observation FROM step WHERE task=?", task)
        assert json.loads(step) == OBSERVE and json.loads(result)["events"]
        assert fresh.one("SELECT COUNT(*) FROM effect") == (1,)


@pytest.mark.parametrize(("point", "calls"), [("after_claim", 0), ("after_send", 1)])
def test_unknown_and_attention_survive_repeated_interruptions(
    tmp_path, setup_runtime, point, calls
):
    runtime = setup_runtime
    task = _submit(runtime)
    runtime.crash_at = point
    with pytest.raises(e2.Crash, match=point):
        runtime.run(task, [OBSERVE])
    runtime.crash_at = "before_attention"
    with pytest.raises(e2.Crash, match="before_attention"):
        runtime.recover()
    assert runtime.store.one("SELECT status FROM effect") == ("sending",)
    assert runtime.store.one("SELECT 1 FROM attention") is None
    fresh = e2.Store(tmp_path / "runtime.sqlite")
    with closing(fresh.db):
        recovered = e2.Runtime(fresh, RecordingVisionProvider(tmp_path))
        assert len(recovered.recover()) == 1
        assert recovered.recover() == []
        assert recovered.run(task, [OBSERVE]) == "person/answer"
        status, reserved, cost = fresh.one("SELECT status,reserved,cost FROM effect")
        assert status == "unknown" and reserved > 0 and cost is None
        assert fresh.one("SELECT COUNT(*) FROM attention WHERE task=?", task) == (1,)
        changed = e2.Mandate("p1", "v1", e2.TOOLS, frozenset({"run-a"}), 0.5, generation=2)
        replacement = recovered.submit("p1", REQUEST, changed)["task"]
        assert recovered.run(replacement, [OBSERVE]) == "person/answer"
        assert len(_calls(tmp_path)) == calls


def test_wrong_project_or_replaced_parent_never_sends(tmp_path, setup_runtime):
    runtime = setup_runtime
    task = _submit(runtime)
    mandate = e2.Mandate("p2", "v1", e2.TOOLS, frozenset({"run-a"}), 0.02)
    with pytest.raises(ValueError):
        runtime.submit("p1", REQUEST, mandate)
    assert (
        runtime.tool(task, mandate, "vision.observe", OBSERVE["args"])["error"] == "inactive_task"
    )
    changed = e2.current_rows()
    changed.reverse()
    runtime.store.tx("UPDATE project SET rows=? WHERE id='p1'", json.dumps(changed))
    assert runtime.run(task, [OBSERVE]) == "person/answer"
    assert _calls(tmp_path) == []


def test_e2_original_and_strengthened_scenarios():
    report = e2.run_all()
    assert report["allPassed"], report["checks"]
    assert report["checks"]["replace_and_slow"]
    assert report["checks"]["observe_without_send"]
    assert report["checks"]["parent_changed_before_send"]


def test_reduced_budget_after_settlement_does_not_buy_again(tmp_path, setup_runtime):
    runtime = setup_runtime
    mandate = e2.Mandate("p1", "v1", e2.TOOLS, frozenset({"run-a"}), 0.05)
    original = runtime.submit("p1", REQUEST, mandate)["task"]
    runtime.crash_at = "after_settle"
    with pytest.raises(e2.Crash):
        runtime.run(original, [OBSERVE])
    changed = runtime.submit("p1", REQUEST, replace(mandate, paid_cap_cny=0.04))["task"]
    assert runtime.run(changed, [OBSERVE]) == "working"
    assert runtime.store.one("SELECT observation FROM step WHERE task=?", changed)[0]
    assert len(_calls(tmp_path)) == 1
    assert runtime.store.one("SELECT status FROM effect WHERE task=?", original) == ("settled",)


def test_cancellation_cannot_be_bypassed_by_changing_cap(tmp_path, setup_runtime):
    runtime = setup_runtime
    original = _submit(runtime)
    runtime.cancel(original)
    changed = e2.Mandate("p1", "v1", e2.TOOLS, frozenset({"run-a"}), 0.1)
    with pytest.raises(ValueError, match="generation"):
        runtime.submit("p1", REQUEST, changed)
    assert runtime.run(original, [OBSERVE]) == "person/cancelled"
    assert not _calls(tmp_path)


def test_old_runtime_results_stay_readable_without_automatic_resend(tmp_path, setup_runtime):
    runtime = setup_runtime
    task = e2.key("task", "p1", "v1", REQUEST)
    old = {
        "project": "p1",
        "parent_version": "v1",
        "tools": sorted(e2.TOOLS),
        "media_scope": ["run-a"],
        "paid_cap_cny": 0.05,
        "max_steps": 12,
        "mode": "apply",
    }
    result = json.dumps({"events": [{"label": "旧结果"}]})
    runtime.store.tx(
        "INSERT INTO task VALUES(?,?,?,?,?)", task, json.dumps(old), REQUEST, None, None
    )
    runtime.store.tx(
        "INSERT INTO effect VALUES(?,?,?,?,?,?,?)",
        "legacy",
        task,
        json.dumps(OBSERVE["args"]),
        "settled",
        0.0084,
        0.0084,
        result,
    )
    fresh = e2.Store(tmp_path / "runtime.sqlite")
    with closing(fresh.db):
        replay = e2.Runtime(fresh, RecordingVisionProvider(tmp_path))
        assert replay.run(task, [OBSERVE]) == "person/blocked"
        assert replay.run(_submit(replay), [OBSERVE]) == "person/answer"
        assert fresh.one("SELECT status,result FROM effect WHERE id='legacy'") == (
            "settled",
            result,
        )
        assert not _calls(tmp_path)


@pytest.mark.parametrize("crash_at", ["after_send", "after_settle"])
def test_rephrasing_does_not_repeat_a_paid_observation(tmp_path, setup_runtime, crash_at):
    runtime = setup_runtime
    mandate = e2.Mandate("p1", "v1", e2.TOOLS, frozenset({"run-a"}), 0.1)
    original = runtime.submit("p1", REQUEST, mandate)["task"]
    runtime.crash_at = crash_at
    with pytest.raises(e2.Crash):
        runtime.run(original, [OBSERVE])
    runtime.recover()
    replacement = runtime.submit("p1", REQUEST + "，务必仔细看", mandate)["task"]
    outcome = runtime.run(replacement, [OBSERVE])
    if crash_at == "after_send":
        assert outcome == "person/answer"
        assert runtime.store.one("SELECT status FROM effect") == ("unknown",)
    else:
        assert outcome == "working"
        reused = runtime.store.one("SELECT observation FROM step WHERE task=?", replacement)
        assert json.loads(reused[0])["events"][0]["label"] == "暴击"
    assert len(_calls(tmp_path)) == 1


def test_parent_conflict_cannot_hide_unverified_charge(tmp_path, setup_runtime):
    runtime = setup_runtime
    task = _submit(runtime)
    runtime.crash_at = "after_send"
    with pytest.raises(e2.Crash):
        runtime.run(task, [OBSERVE])
    assert len(runtime.recover()) == 1
    runtime.store.tx("UPDATE project SET version='v2'")
    assert runtime.run(task, [OBSERVE]) == "person/answer"
    assert runtime.store.one("SELECT question FROM attention") == (e2.CHECK_CHARGE,)
    assert "parent_changed" in runtime.store.one("SELECT proposal FROM task")[0]
    runtime.store.tx("UPDATE attention SET question='unrelated'")
    assert len(runtime.recover()) == 1
    assert runtime.store.one("SELECT question FROM attention") == (e2.CHECK_CHARGE,)
    assert len(_calls(tmp_path)) == 1


def test_revocation_reports_prior_irrevocable_claim(tmp_path, setup_runtime):
    runtime = setup_runtime
    task = _submit(runtime)
    runtime.crash_at = "after_claim"
    with pytest.raises(e2.Crash):
        runtime.run(task, [OBSERVE])
    new = e2.Mandate("p1", "v1", frozenset(), frozenset(), 0, mode="observe", generation=2)
    assert runtime.submit("p1", REQUEST, new)["previousInFlight"]
    assert runtime.cancel(task) == "in_flight"
    assert len(runtime.recover()) == 1
    assert runtime.run(task, [OBSERVE]) == "person/answer"
    assert not _calls(tmp_path)
