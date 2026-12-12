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
from collections.abc import Iterator
from contextlib import contextmanager, nullcontext
from dataclasses import dataclass, field
from decimal import Decimal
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
from gamingcreator.domain.errors import AppError  # noqa: E402
from gamingcreator.infrastructure.writer_lock import ProjectWriterLock  # noqa: E402

FPS = 30
ROOT_RECEIPT = "a" * 64
PRICE_PER_FRAME = 0.0007  # stand-in quote; the real one comes from application/pricing.py
CHECK_CHARGE = "上次观察的结果未知，保留费用预留。请核对账单。"


class Crash(Exception):
    """Simulated process death at an injection point."""


def key(*parts: object) -> str:
    return hashlib.sha256(
        json.dumps(parts, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def root_edl() -> dict[str, Any]:
    return {
        "schemaVersion": "edit-decision-v1",
        "fpsNumerator": FPS,
        "fpsDenominator": 1,
        "segments": [
            {
                "startUs": i * 10_000_000,
                "endUs": i * 10_000_000 + 2_000_000,
                "outputFrames": 60,
                "outputStartFrame": i * 60,
                "sourceDurationUs": 100_000_000,
            }
            for i in range(5)
        ],
    }


def current_rows() -> list[dict[str, Any]]:
    return [
        {
            "clipId": r["clipId"],
            "startUs": r["startUs"],
            "endUs": r["endUs"],
            "speed": {"numerator": 1, "denominator": 1},
            "transitionIn": {"type": "cut", "frames": 0},
        }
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
    work_id: str = "fixture-work"
    parent_receipt: str = ROOT_RECEIPT
    generation: int = 1
    media_hash: str = key("run-a", "offline-fixture")
    tool_version: str = "offline-vision-v1"
    model_version: str = "scripted-v1"

    def document(self) -> str:
        return json.dumps(self.__dict__, default=sorted, sort_keys=True, allow_nan=False)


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
        return {
            "events": [{"label": "暴击", "startUs": args["startUs"] + 200_000}],
            "costCny": args["frames"] * PRICE_PER_FRAME,
        }


class Store:
    def __init__(self, path: Path) -> None:
        self.lock_directory = path.with_name(path.name + ".worker")
        self.lock_directory.mkdir(exist_ok=True)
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
            CREATE TABLE IF NOT EXISTS binding(task TEXT PRIMARY KEY, request_key TEXT,
              work TEXT, parent TEXT, active INTEGER);
            CREATE UNIQUE INDEX IF NOT EXISTS current_request ON binding(request_key)
              WHERE active=1;
            CREATE INDEX IF NOT EXISTS effect_task ON effect(task);
            """
        )

    @contextmanager
    def write(self) -> Iterator[None]:
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            self.db.execute("ROLLBACK")
            raise

    def tx(self, sql: str, *args: Any) -> None:
        if self.db.in_transaction:
            self.db.execute(sql, args)
            return
        with self.write():
            self.db.execute(sql, args)

    @contextmanager
    def sender(self) -> Iterator[bool]:
        """Only the owner may send or declare a previous sender dead."""
        owner = ProjectWriterLock(self.lock_directory)
        try:
            owner.acquire()
        except AppError as error:
            if error.code != "storage.writer_busy":
                raise
            yield False
            return
        try:
            yield True
        finally:
            owner.close()

    def one(self, sql: str, *args: Any) -> Any:
        return self.db.execute(sql, args).fetchone()

    def ask(self, task: str, question: str, options: list[str]) -> None:
        # A parent conflict is also stored in the proposal. It must never displace billing.
        with self.write() if not self.db.in_transaction else nullcontext():
            if self.one("SELECT 1 FROM effect WHERE task=? AND status='unknown'", task):
                question, options = CHECK_CHARGE, ["查看记录", "暂不处理"]
            self.tx(
                "INSERT OR REPLACE INTO attention VALUES(?,?,?)",
                task,
                question,
                json.dumps(options, ensure_ascii=False),
            )


def stage(store: Store, task: str) -> str:
    """Pure first-match stage computed from stored facts only."""
    report, proposal = store.one("SELECT report, proposal FROM task WHERE id=?", task)
    if store.one("SELECT 1 FROM attention WHERE task=?", task):
        return "person/answer"
    if report in ("failed", "blocked", "cancelled", "revoked"):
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
        if (
            project != mandate.project
            or mandate.mode not in {"apply", "observe"}
            or mandate.paid_cap_cny < 0
            or not mandate.work_id
            or mandate.generation < 1
        ):
            raise ValueError("Invalid offline task scope")
        snapshot = self.store.one("SELECT version, rows FROM project WHERE id=?", project)
        if (
            not snapshot
            or snapshot[0] != mandate.parent_version
            or mandate.parent_receipt != ROOT_RECEIPT
        ):
            raise ValueError("Stale parent")
        version, rows = snapshot
        try:
            result = apply_timeline_command(text, json.loads(rows), FPS)
            if not isinstance(result["clips"], list):
                raise ValueError("Missing clip list")
            build_revision(root_edl(), ROOT_RECEIPT, result["clips"])
            return {
                "route": "fast",
                "proposal": result["clips"],
                "model_calls": 0,
                "mode": mandate.mode,
            }
        except CommandError:
            pass
        work = key(project, mandate.work_id)
        request = key(work, text)
        parent = key(version, rows, mandate.parent_receipt)
        task = key("task-v2", request, parent, mandate.document())
        in_flight = False
        with self.store.write():
            if self.store.one("SELECT 1 FROM task WHERE id=?", task):
                return {"route": "agent", "task": task}
            previous = self.store.one(
                "SELECT task,mandate,active FROM binding JOIN task ON task.id=binding.task "
                "WHERE request_key=? ORDER BY binding.rowid DESC LIMIT 1",
                request,
            )
            if previous:
                prior = json.loads(previous[1])
                wider = (
                    not mandate.tools.issubset(prior["tools"])
                    or not mandate.media_scope.issubset(prior["media_scope"])
                    or mandate.paid_cap_cny > prior["paid_cap_cny"]
                    or mandate.max_steps > prior["max_steps"]
                    or (mandate.mode == "apply" and prior["mode"] == "observe")
                )
                if prior["generation"] > mandate.generation or (
                    (wider or not previous[2]) and prior["generation"] == mandate.generation
                ):
                    raise ValueError("Stale permission generation")
                if previous[2]:
                    in_flight = self._stop(previous[0], "revoked")
            self.store.tx(
                "INSERT INTO task VALUES(?,?,?,?,?)", task, mandate.document(), text, None, None
            )
            self.store.tx("INSERT INTO binding VALUES(?,?,?,?,1)", task, request, work, parent)
        return {"route": "agent", "task": task, "previousInFlight": in_flight}

    def _stop(self, task: str, reason: str) -> bool:
        self.store.tx("UPDATE binding SET active=0 WHERE task=?", task)
        self.store.tx("UPDATE task SET report=? WHERE id=?", reason, task)
        self.store.tx(
            "UPDATE effect SET status='cancelled' WHERE task=? AND status='pending'", task
        )
        return bool(self.store.one("SELECT 1 FROM effect WHERE task=? AND status='sending'", task))

    def cancel(self, task: str) -> str:
        """The committed sending claim is irrevocable. Stop all later work."""
        with self.store.write():
            return "in_flight" if self._stop(task, "cancelled") else "cancelled"

    def _current(self, task: str, mandate: Mandate) -> bool:
        binding = self.store.one(
            "SELECT parent,mandate,request_key FROM binding JOIN task ON task.id=binding.task "
            "WHERE binding.task=? AND active=1 AND report IS NULL",
            task,
        )
        if (
            not binding
            or binding[1] != mandate.document()
            or task != key("task-v2", binding[2], binding[0], binding[1])
        ):
            return False
        version, rows = self.store.one(
            "SELECT version,rows FROM project WHERE id=?", mandate.project
        )
        if key(version, rows, mandate.parent_receipt) == binding[0]:
            return True
        self._stop(task, "blocked")
        self.store.tx(
            "UPDATE task SET proposal=? WHERE id=?",
            json.dumps({"status": "unavailable", "reason": "parent_changed"}),
            task,
        )
        self.store.ask(task, "父版本已变化，请核对新版本。", ["基于新版本重做", "放弃"])
        return False

    # ---- tools ----
    def tool(self, task: str, mandate: Mandate, action: str, args: dict[str, Any]) -> Any:
        with self.store.write():
            if not self._current(task, mandate):
                return {"error": "inactive_task"}
        if action not in mandate.tools:
            return {"error": "tool_not_in_mandate", "tool": action}
        if action == "timeline.read":
            return json.loads(
                self.store.one("SELECT rows FROM project WHERE id=?", mandate.project)[0]
            )
        if action == "search.clips":
            if "run-a" not in mandate.media_scope:
                return []
            return [
                {
                    "candidateId": "c-skill-1",
                    "runId": "run-a",
                    "startUs": 41_000_000,
                    "endUs": 42_000_000,
                    "score": "rrf",
                }
            ]
        if action == "vision.observe":
            return self._paid_observe(task, mandate, args)
        if action == "proposal.submit":
            return self._propose(task, mandate, args)
        if action == "person.ask":
            self.store.ask(task, args["question"], args["options"])
            return {"asked": True}
        return {"error": "unknown_tool"}

    def _prior_effect(self, task: str, mandate: Mandate, args: dict[str, Any]) -> Any:
        # A rewritten brief must not buy the same observation twice. A changed
        # grant must not silently replace an earlier call with different arguments.
        payload = json.dumps(args, sort_keys=True)
        previous = self.store.one(
            "SELECT e.id,e.status,e.args,e.result,t.mandate FROM effect e "
            "JOIN task t ON t.id=e.task JOIN binding b ON b.task=t.id "
            "JOIN binding c ON c.work=b.work WHERE c.task=? AND b.task!=c.task "
            "AND (b.request_key=c.request_key OR e.args=?) AND e.status!='cancelled' "
            "ORDER BY (e.status!='settled') DESC,(e.args=?) DESC LIMIT 1",
            task,
            payload,
            payload,
        )
        if previous:
            other, status, stored_args, result, raw = previous
            if status == "settled":
                source = json.loads(raw)
                if stored_args == payload and all(
                    source[k] == getattr(mandate, k)
                    for k in ("media_hash", "tool_version", "model_version")
                ):
                    return json.loads(result)
            self.store.ask(task, "已有调用记录，请先核对原任务与费用。", ["查看记录", "放弃"])
            return {"error": "prior_effect", "effect": other}
        # Old fixtures have no trustworthy work identity. Preserve their results
        # without issuing or adopting an observation under a different authority.
        legacy = self.store.one(
            "SELECT e.id FROM effect e JOIN task t ON t.id=e.task "
            "LEFT JOIN binding b ON b.task=t.id WHERE b.task IS NULL "
            "AND e.status!='cancelled' AND json_extract(t.mandate,'$.project')=?",
            mandate.project,
        )
        if legacy:
            self.store.ask(task, "请核对旧版调用记录。", ["查看记录", "放弃"])
            return {"error": "prior_effect", "effect": legacy[0]}
        return None

    def _reserve(self, task: str, mandate: Mandate, effect: str, args: dict[str, Any]) -> Any:
        if not self._current(task, mandate) or stage(self.store, task) != "working":
            return {"error": "inactive_task"}
        row = self.store.one("SELECT status,result FROM effect WHERE id=?", effect)
        if row:
            if row[0] == "settled":
                return json.loads(row[1])
            if row[0] != "pending":
                return {"error": "send_outcome_unknown", "effect": effect}
        prior = self._prior_effect(task, mandate, args)
        if prior is not None:
            return prior
        quote = Decimal(args["frames"]) * Decimal(str(PRICE_PER_FRAME))
        work = key(mandate.project, mandate.work_id)
        commitments = self.store.db.execute(
            "SELECT COALESCE(cost,reserved) FROM effect JOIN binding ON effect.task=binding.task "
            "WHERE work=? AND status!='cancelled' AND effect.id!=?",
            (work, effect),
        )
        spent = sum((Decimal(str(value)) for (value,) in commitments), Decimal(0))
        if spent + quote > Decimal(str(mandate.paid_cap_cny)):
            self.store.ask(
                task,
                f"本作品已有 ¥{spent} 的费用或预留，本次预计 ¥{quote}，超出上限。",
                ["调整任务", "不观察"],
            )
            return {"error": "over_cap", "quoteCny": float(quote)}
        if not row:
            self.store.tx(
                "INSERT INTO effect VALUES(?,?,?,?,?,?,?)",
                effect,
                task,
                json.dumps(args, sort_keys=True),
                "pending",
                float(quote),
                None,
                None,
            )
        return None

    def _paid_observe(self, task: str, mandate: Mandate, args: dict[str, Any]) -> Any:
        if (
            "vision.observe" not in mandate.tools
            or args.get("runId") not in mandate.media_scope
            or args.get("runId") != "run-a"
            or mandate.media_hash != key("run-a", "offline-fixture")
        ):
            return {"error": "media_out_of_scope"}
        if (
            set(args) != {"runId", "frames", "startUs", "endUs"}
            or any(type(args[k]) is not int for k in ("frames", "startUs", "endUs"))
            or not (
                0 < args["frames"] <= 1000 and 0 <= args["startUs"] < args["endUs"] <= 100_000_000
            )
        ):
            return {"error": "invalid_observation"}
        if mandate.mode == "observe":
            return {"status": "would_observe", "frames": args["frames"]}
        effect = key("vision.observe", task, args)
        with self.store.write():
            existing = self._reserve(task, mandate, effect, args)
            if existing is not None:
                return existing
        self._maybe_crash("after_intent")
        with self.store.sender() as owner:
            if not owner:
                return {"error": "sender_busy"}
            with self.store.write():
                existing = self._reserve(task, mandate, effect, args)
                if existing is not None:
                    return existing
                claimed = self.store.db.execute(
                    "UPDATE effect SET status='sending' WHERE id=? AND status='pending'", (effect,)
                )
                if claimed.rowcount != 1:
                    return {"error": "sender_busy"}
            self._maybe_crash("after_claim")
            result = self.provider.observe(effect, args)
            self._maybe_crash("after_send")
            with self.store.write():
                self.store.tx(
                    "UPDATE effect SET status='settled',cost=?,result=? "
                    "WHERE id=? AND status='sending'",
                    result["costCny"],
                    json.dumps(result),
                    effect,
                )
            self._maybe_crash("after_settle")
            return result

    def _propose(self, task: str, mandate: Mandate, args: dict[str, Any]) -> Any:
        try:
            build_revision(root_edl(), ROOT_RECEIPT, args["clips"])
        except ValueError as error:
            return {"error": "invalid_state", "detail": str(error)}
        status = "would_apply" if mandate.mode == "observe" else "ready"
        with self.store.write():
            if not self._current(task, mandate) or stage(self.store, task) != "working":
                return {"error": "inactive_task"}
            self.store.tx(
                "UPDATE task SET proposal=? WHERE id=?",
                json.dumps({"status": status, "clips": args["clips"]}),
                task,
            )
        return {"status": status}

    # ---- ReAct loop with a scripted model ----
    def run(self, task: str, script: list[dict[str, Any]]) -> str:
        mandate_raw = json.loads(self.store.one("SELECT mandate FROM task WHERE id=?", task)[0])
        mandate = Mandate(
            **{
                **mandate_raw,
                "tools": frozenset(mandate_raw["tools"]),
                "media_scope": frozenset(mandate_raw["media_scope"]),
            }
        )
        with self.store.write():
            if not self._current(task, mandate):
                return (
                    stage(self.store, task)
                    if stage(self.store, task) != "working"
                    else "person/blocked"
                )
        done = self.store.one(
            "SELECT COUNT(*) FROM step WHERE task=? AND observation IS NOT NULL", task
        )[0]
        for n in range(done, len(script)):
            with self.store.write():
                if stage(self.store, task) != "working" or not self._current(task, mandate):
                    break
                if n >= mandate.max_steps:
                    self._stop(task, "failed")
                    break
                self.store.tx(
                    "INSERT OR IGNORE INTO step VALUES(?,?,?,NULL)",
                    task,
                    n,
                    json.dumps(script[n], sort_keys=True, allow_nan=False),
                )
                raw, recorded = self.store.one(
                    "SELECT action,observation FROM step WHERE task=? AND n=?", task, n
                )
                if recorded is not None:
                    continue
                action = json.loads(raw)
            self._maybe_crash("after_step_intent")
            observation = self.tool(task, mandate, action["tool"], action.get("args", {}))
            error = observation.get("error") if isinstance(observation, dict) else None
            if error in ("sender_busy", "send_outcome_unknown", "inactive_task"):
                break
            with self.store.write():
                if not self._current(task, mandate):
                    break
                self.store.tx(
                    "UPDATE step SET observation=? WHERE task=? AND n=? AND observation IS NULL",
                    json.dumps(observation, ensure_ascii=False),
                    task,
                    n,
                )
                if error and not self.store.one("SELECT 1 FROM attention WHERE task=?", task):
                    self._stop(task, "blocked")
                    break
        return stage(self.store, task)

    def recover(self) -> list[str]:
        """An absent sender and a durable claim leave a charge to reconcile, never to retry."""
        with self.store.sender() as owner:
            if not owner:
                return []
            with self.store.write():
                unknown = self.store.db.execute(
                    "SELECT id,task FROM effect WHERE status='sending' OR (status='unknown' AND "
                    "NOT EXISTS (SELECT 1 FROM attention WHERE attention.task=effect.task "
                    "AND question=?))",
                    (CHECK_CHARGE,),
                ).fetchall()
                for effect, task in unknown:
                    self.store.tx("UPDATE effect SET status='unknown' WHERE id=?", effect)
                    self._maybe_crash("before_attention")
                    self.store.ask(
                        task,
                        CHECK_CHARGE,
                        ["查看记录", "暂不处理"],
                    )
                return [effect for effect, _ in unknown]


TOOLS = frozenset(
    {"timeline.read", "search.clips", "vision.observe", "proposal.submit", "person.ask"}
)


def replacement_script(script_extra: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    rows = current_rows()
    # Use the fifth source range in slot two and keep the others by swapping the two clips.
    replacement = {**rows[4], "startUs": 41_000_000, "speed": {"numerator": 1, "denominator": 2}}
    new_state = [rows[0], replacement, *rows[2:4], rows[1]]
    observe = {
        "tool": "vision.observe",
        "args": {"runId": "run-a", "startUs": 41_000_000, "endUs": 42_000_000, "frames": 12},
    }
    return [
        {"tool": "timeline.read"},
        {"tool": "search.clips", "args": {"q": "暴击"}},
        *(script_extra or [observe]),
        {"tool": "proposal.submit", "args": {"clips": new_state}},
    ]


def scenario(
    name: str,
    tmp: Path,
    *,
    crash_at: str | None = None,
    mode: str = "apply",
    cap: float = 0.05,
    tools: frozenset[str] = TOOLS,
    bump_version: bool = False,
    script_extra: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    work = tmp / name
    work.mkdir()
    store = Store(work / "runtime.sqlite")
    provider = FakeVisionProvider(work / "remote.json")
    store.tx("INSERT INTO project VALUES(?,?,?)", "p1", "v1", json.dumps(current_rows()))
    runtime = Runtime(store, provider, crash_at=crash_at)
    mandate = Mandate("p1", "v1", tools, frozenset({"run-a"}), cap, mode=mode)
    entry = runtime.submit("p1", "把第2个镜头换成同一场战斗里打出暴击的画面并慢放", mandate)
    rows = current_rows()
    script = replacement_script(script_extra)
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
    clips = json.loads(proposal).get("clips") if proposal else None
    second = build_revision(root_edl(), ROOT_RECEIPT, clips)["segments"][1] if clips else None
    version = store.one("SELECT version FROM project WHERE id='p1'")[0]
    store.db.close()
    return {
        "scenario": name,
        "route": entry["route"],
        "crashedAt": crashed,
        "stage": final,
        "providerCalls": provider.calls(),
        "effects": effects,
        "attention": attention[0] if attention else None,
        "proposalStatus": json.loads(proposal)["status"] if proposal else None,
        "replacedAndSlowed": bool(
            second
            and clips
            and clips[1]["clipId"] == rows[4]["clipId"]
            and second["startUs"] == 41_000_000
            and second["endUs"] == 42_000_000
            and second["outputFrames"] == 60
        ),
        "projectVersion": version,
    }


def run_all() -> dict[str, Any]:
    with tempfile.TemporaryDirectory(dir=ROOT / ".cache", ignore_cleanup_errors=True) as raw:
        tmp = Path(raw)
        fast_store = Store(tmp / "fast.sqlite")
        fast_store.tx("INSERT INTO project VALUES('p1','v1',?)", json.dumps(current_rows()))
        fast = Runtime(fast_store, FakeVisionProvider(tmp / "fast-remote.json")).submit(
            "p1", "删掉第5个镜头，第1个镜头慢放", Mandate("p1", "v1", TOOLS, frozenset(), 0)
        )
        fast_store.db.close()
        dup = [
            {
                "tool": "vision.observe",
                "args": {
                    "runId": "run-a",
                    "startUs": 41_000_000,
                    "endUs": 43_000_000,
                    "frames": 12,
                },
            }
        ] * 2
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
        and results[2]["effects"][0][0] == "unknown"
        and results[2]["effects"][0][1] > 0,
        "crash_after_settle_continues": results[3]["providerCalls"] == 1
        and results[3]["proposalStatus"] == "ready",
        "mandate_blocks_tool": results[4]["providerCalls"] == 0,
        "cap_asks_before_send": results[5]["providerCalls"] == 0
        and results[5]["stage"] == "person/answer",
        "stale_parent_unavailable": results[6]["proposalStatus"] == "unavailable",
        "observe_mode_no_mutation": results[7]["proposalStatus"] == "would_apply"
        and results[7]["projectVersion"] == "v1",
        "duplicate_call_idempotent": results[8]["providerCalls"] == 1,
        "parent_changed_before_send": results[6]["providerCalls"] == 0,
        "observe_without_send": results[7]["providerCalls"] == 0 and results[7]["effects"] == [],
        "replace_and_slow": results[0]["replacedAndSlowed"],
    }
    return {
        "spike": "e2-agent-runtime",
        "checks": checks,
        "allPassed": all(checks.values()),
        "fastPath": {k: v for k, v in fast.items() if k != "proposal"},
        "scenarios": results,
    }


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output")
    args = parser.parse_args()
    (ROOT / ".cache").mkdir(exist_ok=True)
    result = run_all()
    text = json.dumps(result, ensure_ascii=False, indent=2)
    if args.output:
        Path(args.output).write_text(text + "\n", encoding="utf-8")
    print(
        json.dumps(
            {"checks": result["checks"], "allPassed": result["allPassed"]},
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if result["allPassed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
