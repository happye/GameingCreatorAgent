"""Spike E2: a minimal agent-runtime kernel with crash injection (no network, scripted model).

Borrowed from dsh-superagent and adapted to a single-user, paid-call-gated creative tool:

* Mandate frozen per task (project, parent version, tool scopes, media scope, paid cap, steps).
* Deterministic gate before any model work: the rule fast path answers first (E1).
* ReAct loop: the model proposes one tool call; the host validates scope, budget and arguments.
* State over action: the final proposal is a full ordered clip state, validated by the project's
  real `build_revision`; a changed parent version makes the proposal `unavailable`.
* Paid effects use a transactional outbox with a content-hash id and a *sending* state, so a crash
  between send and settle becomes `unknown` plus one structured Attention, never an automatic resend
  (superagent itself is at-least-once here; a paid call cannot be).
* Stage is a pure first-match function of stored facts; observe mode records "would apply".

The provider is a fake that persists its invocation count outside the store, standing in for the
remote side. Each scenario asserts the invariants and the script prints a JSON report.

Run: .venv/Scripts/python.exe -B scripts/spikes/e2_agent_runtime.py [--output path]
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from gamingcreator.application.creation_editing import (  # noqa: E402
    build_revision,
    editable_clips,
)
from gamingcreator.application.timeline_commands import (  # noqa: E402
    CommandError,
    apply_timeline_command,
)

FPS = 30
ROOT_RECEIPT = "a" * 64
PRICE_PER_FRAME = 0.0007  # stand-in quote; the real one comes from application/pricing.py


class Crash(Exception):
    """Simulated process death at an injection point."""


def key(*parts: object) -> str:
    return hashlib.sha256(json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def root_edl() -> dict[str, Any]:
    return {
        "schemaVersion": "edit-decision-v1",
        "fpsNumerator": FPS,
        "fpsDenominator": 1,
        "segments": [
            {"startUs": i * 10_000_000, "endUs": i * 10_000_000 + 2_000_000, "outputFrames": 60,
             "outputStartFrame": i * 60, "sourceDurationUs": 100_000_000}
            for i in range(5)
        ],
    }


def current_rows() -> list[dict[str, Any]]:
    return [
        {"clipId": r["clipId"], "startUs": r["startUs"], "endUs": r["endUs"],
         "speed": {"numerator": 1, "denominator": 1}, "transitionIn": {"type": "cut", "frames": 0}}
        for r in editable_clips(root_edl(), ROOT_RECEIPT)
    ]


@dataclass(frozen=True)
class Mandate:
    project: str
    parent_version: str
    tools: frozenset[str]
    media_scope: frozenset[str]
    paid_cap_cny: float
    max_steps: int = 12
    mode: str = "apply"  # or "observe"


class FakeVisionProvider:
    """Remote side: its counter survives the host's crash/restart."""

    def __init__(self, ledger: Path) -> None:
        self.ledger = ledger
        if not ledger.exists():
            ledger.write_text("{}", encoding="utf-8")

    def calls(self, effect_id: str | None = None) -> int:
        data = json.loads(self.ledger.read_text(encoding="utf-8"))
        return data.get(effect_id, 0) if effect_id else sum(data.values())

    def observe(self, effect_id: str, args: dict[str, Any]) -> dict[str, Any]:
        data = json.loads(self.ledger.read_text(encoding="utf-8"))
        data[effect_id] = data.get(effect_id, 0) + 1
        self.ledger.write_text(json.dumps(data), encoding="utf-8")
        return {"events": [{"label": "暴击", "startUs": args["startUs"] + 200_000}],
                "costCny": args["frames"] * PRICE_PER_FRAME}


class Store:
    def __init__(self, path: Path) -> None:
        self.db = sqlite3.connect(path, isolation_level=None)
        self.db.executescript(
            """
            PRAGMA journal_mode=WAL;
            CREATE TABLE IF NOT EXISTS project(id TEXT PRIMARY KEY, version TEXT, rows TEXT);
            CREATE TABLE IF NOT EXISTS task(id TEXT PRIMARY KEY, mandate TEXT, request TEXT,
              report TEXT, proposal TEXT);
            CREATE TABLE IF NOT EXISTS step(task TEXT, n INTEGER, action TEXT, observation TEXT,
              PRIMARY KEY(task, n));
            CREATE TABLE IF NOT EXISTS effect(id TEXT PRIMARY KEY, task TEXT, args TEXT,
              status TEXT, reserved REAL, cost REAL, result TEXT);
            CREATE TABLE IF NOT EXISTS attention(task TEXT PRIMARY KEY, question TEXT,
              options TEXT);
            """
        )

    def tx(self, sql: str, *args: Any) -> None:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            self.db.execute(sql, args)
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def one(self, sql: str, *args: Any) -> Any:
        return self.db.execute(sql, args).fetchone()

    def ask(self, task: str, question: str, options: list[str]) -> None:
        # One structured question per task: a new one replaces the old one (superagent rule).
        self.tx("INSERT OR REPLACE INTO attention VALUES(?,?,?)", task, question,
                json.dumps(options, ensure_ascii=False))


def stage(store: Store, task: str) -> str:
    """Pure first-match stage computed from stored facts only."""
    report, proposal = store.one("SELECT report, proposal FROM task WHERE id=?", task)
    if store.one("SELECT 1 FROM attention WHERE task=?", task):
        return "person/answer"
    if report in ("failed", "blocked"):
        return f"person/{report}"
    if proposal and json.loads(proposal)["status"] in ("ready", "would_apply"):
        return "person/review"
    if report == "applied":
        return "done"
    return "working"


@dataclass
class Runtime:
    store: Store
    provider: FakeVisionProvider
    crash_at: str | None = None
    log: list[str] = field(default_factory=list)

    def _maybe_crash(self, point: str) -> None:
        if self.crash_at == point:
            self.crash_at = None
            raise Crash(point)

    # ---- unified entry: deterministic fast path first ----
    def submit(self, project: str, text: str, mandate: Mandate) -> dict[str, Any]:
        version, rows = self.store.one("SELECT version, rows FROM project WHERE id=?", project)
        try:
            result = apply_timeline_command(text, json.loads(rows), FPS)
            build_revision(root_edl(), ROOT_RECEIPT, result["clips"])
            return {"route": "fast", "proposal": result["clips"], "model_calls": 0}
        except CommandError:
            pass
        task = key("task", project, version, text)
        self.store.tx("INSERT OR IGNORE INTO task VALUES(?,?,?,?,?)", task,
                      json.dumps(mandate.__dict__, default=sorted), text, None, None)
        return {"route": "agent", "task": task}

    # ---- tools ----
    def tool(self, task: str, mandate: Mandate, action: str, args: dict[str, Any]) -> Any:
        if action not in mandate.tools:
            return {"error": "tool_not_in_mandate", "tool": action}
        if action == "timeline.read":
            return json.loads(self.store.one("SELECT rows FROM project WHERE id=?",
                                             mandate.project)[0])
        if action == "search.clips":
            return [{"candidateId": "c-skill-1", "runId": "run-a", "startUs": 41_000_000,
                     "endUs": 43_000_000, "score": "rrf"}]
        if action == "vision.observe":
            return self._paid_observe(task, mandate, args)
        if action == "proposal.submit":
            return self._propose(task, mandate, args)
        if action == "person.ask":
            self.store.ask(task, args["question"], args["options"])
            return {"asked": True}
        return {"error": "unknown_tool"}

    def _paid_observe(self, task: str, mandate: Mandate, args: dict[str, Any]) -> Any:
        if args.get("runId") not in mandate.media_scope:
            return {"error": "media_out_of_scope"}
        effect = key("vision.observe", task, args)  # same args -> same effect, never twice
        row = self.store.one("SELECT status, result FROM effect WHERE id=?", effect)
        if row and row[0] == "settled":
            return json.loads(row[1])
        if row and row[0] in ("sending", "unknown"):
            return {"error": "send_outcome_unknown", "effect": effect}
        quote = args["frames"] * PRICE_PER_FRAME
        spent = self.store.one(
            "SELECT COALESCE(SUM(COALESCE(cost, reserved)),0) FROM effect WHERE task=?", task)[0]
        if not row and spent + quote > mandate.paid_cap_cny + 1e-9:
            self.store.ask(task, f"这次观察估算 ¥{quote:.4f}，会超出本任务上限 "
                           f"¥{mandate.paid_cap_cny:.2f}。是否单独授权？", ["授权这一次", "不观察"])
            return {"error": "over_cap", "quoteCny": quote}
        if not row:  # intent + reservation commit before any send
            self.store.tx("INSERT INTO effect VALUES(?,?,?,?,?,?,?)", effect, task,
                          json.dumps(args), "pending", quote, None, None)
        self._maybe_crash("after_intent")
        self.store.tx("UPDATE effect SET status='sending' WHERE id=?", effect)
        result = self.provider.observe(effect, args)
        self._maybe_crash("after_send")
        self.store.tx("UPDATE effect SET status='settled', cost=?, result=? WHERE id=?",
                      result["costCny"], json.dumps(result), effect)
        self._maybe_crash("after_settle")
        return result

    def _propose(self, task: str, mandate: Mandate, args: dict[str, Any]) -> Any:
        version = self.store.one("SELECT version FROM project WHERE id=?", mandate.project)[0]
        if version != mandate.parent_version:
            proposal = {"status": "unavailable", "reason": "parent_changed"}
            self.store.tx("UPDATE task SET proposal=? WHERE id=?", json.dumps(proposal), task)
            self.store.ask(task, "你在任务进行中保存了新版本，是否基于新版本重新生成？",
                           ["基于新版本重做", "放弃"])
            return proposal
        try:
            build_revision(root_edl(), ROOT_RECEIPT, args["clips"])
        except ValueError as error:
            return {"error": "invalid_state", "detail": str(error)}
        status = "would_apply" if mandate.mode == "observe" else "ready"
        self.store.tx("UPDATE task SET proposal=? WHERE id=?",
                      json.dumps({"status": status, "clips": args["clips"]}), task)
        return {"status": status}

    # ---- ReAct loop with a scripted model ----
    def run(self, task: str, script: list[dict[str, Any]]) -> str:
        mandate_raw = json.loads(self.store.one("SELECT mandate FROM task WHERE id=?", task)[0])
        mandate = Mandate(**{**mandate_raw, "tools": frozenset(mandate_raw["tools"]),
                             "media_scope": frozenset(mandate_raw["media_scope"])})
        done = self.store.one("SELECT COUNT(*) FROM step WHERE task=?", task)[0]
        for n in range(done, len(script)):
            if n >= mandate.max_steps:
                self.store.tx("UPDATE task SET report='failed' WHERE id=?", task)
                break
            if stage(self.store, task).startswith("person/"):
                break
            action = script[n]
            observation = self.tool(task, mandate, action["tool"], action.get("args", {}))
            self.store.tx("INSERT INTO step VALUES(?,?,?,?)", task, n, json.dumps(action),
                          json.dumps(observation, ensure_ascii=False))
        return stage(self.store, task)

    def recover(self) -> list[str]:
        """Restart: `sending` means the outcome is unknown – keep the reservation, ask once."""
        unknown = self.store.db.execute(
            "SELECT id, task FROM effect WHERE status='sending'").fetchall()
        for effect, task in unknown:
            self.store.tx("UPDATE effect SET status='unknown' WHERE id=?", effect)
            self.store.ask(task, "上次视觉观察在发送后中断，可能已计费。请核对账单后选择。",
                           ["按原报价重发一次", "放弃这次观察"])
        return [effect for effect, _ in unknown]


TOOLS = frozenset({"timeline.read", "search.clips", "vision.observe", "proposal.submit",
                   "person.ask"})


def scenario(name: str, tmp: Path, *, crash_at: str | None = None, mode: str = "apply",
             cap: float = 0.05, tools: frozenset[str] = TOOLS, bump_version: bool = False,
             script_extra: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    work = tmp / name
    work.mkdir()
    store = Store(work / "runtime.sqlite")
    provider = FakeVisionProvider(work / "remote.json")
    store.tx("INSERT INTO project VALUES(?,?,?)", "p1", "v1", json.dumps(current_rows()))
    runtime = Runtime(store, provider, crash_at=crash_at)
    mandate = Mandate("p1", "v1", tools, frozenset({"run-a"}), cap, mode=mode)
    entry = runtime.submit("p1", "把第2个镜头换成同一场战斗里打出暴击的画面并慢放", mandate)
    rows = current_rows()
    new_state = [rows[0], {**rows[1], "speed": {"numerator": 1, "denominator": 2}}, *rows[2:]]
    observe = {"tool": "vision.observe",
               "args": {"runId": "run-a", "startUs": 41_000_000, "endUs": 43_000_000,
                        "frames": 12}}
    script = [{"tool": "timeline.read"}, {"tool": "search.clips", "args": {"q": "暴击"}},
              *(script_extra or [observe]), {"tool": "proposal.submit",
                                             "args": {"clips": new_state}}]
    crashed = None
    try:
        if bump_version:
            runtime.run(entry["task"], script[:2])
            store.tx("UPDATE project SET version='v2' WHERE id='p1'")
        final = runtime.run(entry["task"], script)
    except Crash as error:
        crashed = str(error)
        store.db.close()  # process death releases its handles
        store = Store(work / "runtime.sqlite")  # restart: fresh connection
        runtime = Runtime(store, provider)
        unknown = runtime.recover()
        final = runtime.run(entry["task"], script)
        runtime.log.append(f"recovered unknown={len(unknown)}")
    attention = store.one("SELECT question FROM attention WHERE task=?", entry["task"])
    effects = store.db.execute("SELECT status, reserved, cost FROM effect").fetchall()
    proposal = store.one("SELECT proposal FROM task WHERE id=?", entry["task"])[0]
    version = store.one("SELECT version FROM project WHERE id='p1'")[0]
    store.db.close()
    return {
        "scenario": name, "route": entry["route"], "crashedAt": crashed, "stage": final,
        "providerCalls": provider.calls(), "effects": effects,
        "attention": attention[0] if attention else None,
        "proposalStatus": json.loads(proposal)["status"] if proposal else None,
        "projectVersion": version,
    }


def run_all() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache", ignore_cleanup_errors=True) as raw:
        tmp = Path(raw)
        fast_store = Store(tmp / "fast.sqlite")
        fast_store.tx("INSERT INTO project VALUES('p1','v1',?)", json.dumps(current_rows()))
        fast = Runtime(fast_store, FakeVisionProvider(tmp / "fast-remote.json")).submit(
            "p1", "删掉第5个镜头，第1个镜头慢放", Mandate("p1", "v1", TOOLS, frozenset(), 0))
        fast_store.db.close()
        dup = [{"tool": "vision.observe", "args": {"runId": "run-a", "startUs": 41_000_000,
                                                   "endUs": 43_000_000, "frames": 12}}] * 2
        results = [
            scenario("happy", tmp),
            scenario("crash_after_intent", tmp, crash_at="after_intent"),
            scenario("crash_after_send", tmp, crash_at="after_send"),
            scenario("crash_after_settle", tmp, crash_at="after_settle"),
            scenario("tool_outside_mandate", tmp, tools=TOOLS - {"vision.observe"}),
            scenario("over_cap", tmp, cap=0.001),
            scenario("parent_changed", tmp, bump_version=True),
            scenario("observe_mode", tmp, mode="observe"),
            scenario("duplicate_call", tmp, script_extra=dup),
        ]
    checks = {
        "fast_path_no_model": fast["route"] == "fast" and fast["model_calls"] == 0,
        "happy_one_paid_call": results[0]["providerCalls"] == 1
        and results[0]["stage"] == "person/review",
        "crash_before_send_sends_once": results[1]["providerCalls"] == 1
        and results[1]["proposalStatus"] == "ready",
        "crash_after_send_never_resends": results[2]["providerCalls"] == 1
        and results[2]["stage"] == "person/answer"
        and results[2]["effects"][0][0] == "unknown" and results[2]["effects"][0][1] > 0,
        "crash_after_settle_continues": results[3]["providerCalls"] == 1
        and results[3]["proposalStatus"] == "ready",
        "mandate_blocks_tool": results[4]["providerCalls"] == 0,
        "cap_asks_before_send": results[5]["providerCalls"] == 0
        and results[5]["stage"] == "person/answer",
        "stale_parent_unavailable": results[6]["proposalStatus"] == "unavailable",
        "observe_mode_no_mutation": results[7]["proposalStatus"] == "would_apply"
        and results[7]["projectVersion"] == "v1",
        "duplicate_call_idempotent": results[8]["providerCalls"] == 1,
    }
    return {"spike": "e2-agent-runtime", "checks": checks, "allPassed": all(checks.values()),
            "fastPath": {k: v for k, v in fast.items() if k != "proposal"}, "scenarios": results}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output")
    args = parser.parse_args()
    (ROOT / ".cache").mkdir(exist_ok=True)
    result = run_all()
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(json.dumps({"checks": result["checks"], "allPassed": result["allPassed"]},
                     ensure_ascii=False, indent=2))
    return 0 if result["allPassed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
