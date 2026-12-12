"""Loopback-only UI for the E2 scripted observation exercise."""

import argparse
import json
import re
import sqlite3
from contextlib import closing
from decimal import Decimal
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Lock
from uuid import uuid4

import e2_agent_runtime as e2

SCENARIOS = {"normal", "limit", "unknown", "conflict"}
REQUEST = "把第2个镜头换成同一场战斗里打出暴击的画面并慢放"
TITLES = {
    "timeline.read": "读取时间线",
    "search.clips": "查找暴击画面",
    "vision.observe": "复看选段",
    "proposal.submit": "校验草稿",
}


def start(runtime, scenario):
    project = uuid4().hex
    runtime.store.tx(
        "INSERT INTO project VALUES(?, 'v1', ?)", project, json.dumps(e2.current_rows())
    )
    mandate = e2.Mandate(
        project,
        "v1",
        e2.TOOLS,
        frozenset({"run-a"}),
        0.001 if scenario == "limit" else 0.05,
        mode="apply" if scenario in {"limit", "unknown"} else "observe",
        work_id=scenario,
    )
    runtime.submit(project, REQUEST, mandate)


def step_detail(tool, data):
    if tool == "timeline.read":
        return f"原方案共 {len(data)} 镜"
    if tool == "search.clips":
        return "、".join(f"{row['startUs'] / 1e6:g}–{row['endUs'] / 1e6:g} 秒" for row in data)
    if tool == "vision.observe":
        if data.get("status") == "would_observe":
            return f"预计复看 {data['frames']} 帧，只读演练跳过发送"
        return "、".join(
            f"{event['startUs'] / 1e6:g} 秒 {event['label']}" for event in data["events"]
        )
    return "校验通过，待查看" if data.get("status") == "would_apply" else "请核对结果"


def draft_rows(proposal):
    if not proposal:
        return []
    result = json.loads(proposal)
    if result["status"] != "would_apply":
        return []
    clips = result["clips"]
    e2.build_revision(e2.root_edl(), e2.ROOT_RECEIPT, clips)
    sources = {row["clipId"]: i for i, row in enumerate(e2.current_rows(), 1)}
    return [
        {
            "position": i,
            "source": sources[row["clipId"]],
            "startUs": row["startUs"],
            "endUs": row["endUs"],
            "speed": f"{row['speed']['numerator'] / row['speed']['denominator']:g}",
        }
        for i, row in enumerate(clips, 1)
    ]


def snapshot(db, selected=None):
    history = [
        {"id": task, "scenario": name, "unknown": bool(unknown)}
        for task, name, unknown in db.execute(
            "SELECT id,json_extract(mandate,'$.work_id'),EXISTS(SELECT 1 FROM effect "
            "WHERE effect.task=task.id AND status IN ('unknown','sending')) "
            "FROM task ORDER BY rowid DESC"
        )
    ]
    task = selected or history[0]["id"]
    record = db.execute(
        "SELECT mandate,request,report,proposal FROM task WHERE id=?", (task,)
    ).fetchone()
    if not record:
        return None
    raw, text, report, proposal = record
    mandate = json.loads(raw)
    steps = []
    for action, observation in db.execute(
        "SELECT action,observation FROM step WHERE task=? AND observation IS NOT NULL ORDER BY n",
        (task,),
    ):
        tool = json.loads(action)["tool"]
        data = json.loads(observation)
        if not (isinstance(data, dict) and data.get("error")):
            steps.append({"title": TITLES[tool], "detail": step_detail(tool, data)})
    spent = reserved = Decimal(0)
    unknown = False
    for status, quote, cost in db.execute(
        "SELECT status,reserved,cost FROM effect WHERE task=? AND status!='cancelled'", (task,)
    ):
        if cost is None:
            reserved += Decimal(str(quote))
            unknown |= status in {"unknown", "sending"}
        else:
            spent += Decimal(str(cost))
    question = db.execute("SELECT question FROM attention WHERE task=?", (task,)).fetchone()
    draft = draft_rows(proposal)
    # The validated proposal can commit before the final step acknowledgement.
    if draft and len(steps) == len(e2.replacement_script()) - 1:
        steps.append({"title": TITLES["proposal.submit"], "detail": "已从保存的草稿核验"})
    if report == "cancelled":
        stage = "cancelled"
    elif question or report or unknown:
        stage = "blocked"
    else:
        stage = "review" if draft else "working"
    reason = question[0] if question else ""
    if unknown:
        reason = e2.CHECK_CHARGE
    elif stage == "blocked" and not reason:
        reason = "当前演练无法继续，请重新演练。"
    return {
        "taskId": task,
        "history": history,
        "archived": task != history[0]["id"],
        "scenario": mandate["work_id"],
        "request": text,
        "stage": stage,
        "revision": len(steps) + int(stage == "blocked") + 2 * int(stage == "cancelled"),
        "steps": steps,
        "total": len(e2.replacement_script()),
        "spent": f"{spent:.4f}",
        "reserved": f"{reserved:.4f}",
        "cap": str(mandate["paid_cap_cny"]),
        "unknown": unknown,
        "reason": reason,
        "draft": draft,
        "canCancel": stage in {"working", "review", "blocked"},
    }


def advance(runtime, current):
    task = current["taskId"]
    count = len(current["steps"])
    if count == 2 and current["scenario"] == "conflict":
        runtime.store.tx(
            "UPDATE project SET version='v2' WHERE id=json_extract("
            "(SELECT mandate FROM task WHERE id=?),'$.project')",
            task,
        )
    if current["scenario"] == "unknown":
        runtime.crash_at = "after_send"
    try:
        runtime.run(task, e2.replacement_script()[: count + 1])
    except e2.Crash:
        runtime.recover()


class Exercise:
    def __init__(self, directory: Path):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / "runtime.sqlite"
        self.lock = Lock()
        self.owner = e2.ProjectWriterLock(directory)
        self.owner.acquire()
        try:
            self.provider = e2.FakeVisionProvider(directory / "fake.json")
            store = e2.Store(self.path)
            with closing(store.db):
                runtime = e2.Runtime(store, self.provider)
                runtime.recover()
                if not store.one("SELECT 1 FROM task"):
                    start(runtime, "normal")
        except BaseException:
            self.owner.close()
            raise

    def read(self, selected=None):
        with self.lock, closing(sqlite3.connect(self.path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("BEGIN")
            return snapshot(db, selected)

    def change(self, body):
        with self.lock:
            store = e2.Store(self.path)
            with closing(store.db):
                current = snapshot(store.db)
                if (
                    body.get("taskId") != current["taskId"]
                    or body.get("revision") != current["revision"]
                ):
                    return 409, {"error": "演练已更新，请查看最新状态。"}
                runtime = e2.Runtime(store, self.provider)
                action = body.get("action")
                if action == "restart" and body.get("scenario") in SCENARIOS:
                    start(runtime, body["scenario"])
                elif action == "cancel" and current["canCancel"]:
                    runtime.cancel(current["taskId"])
                elif action == "advance" and current["stage"] == "working":
                    advance(runtime, current)
                else:
                    return 400, {"error": "当前状态不支持此操作。"}
                return 200, snapshot(store.db)


class Handler(BaseHTTPRequestHandler):
    timeout = 5

    def reply(self, code, data):
        html = isinstance(data, bytes)
        content = data if html else json.dumps(data, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header(
            "Content-Type", ("text/html" if html else "application/json") + "; charset=utf-8"
        )
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host:
            return self.reply(403, {"error": "仅限本机访问。"})
        if self.path == "/":
            return self.reply(200, Path(__file__).with_suffix(".html").read_bytes())
        match = re.fullmatch(r"/api/task(?:\?task=([0-9a-f]{64}))?", self.path)
        if match:
            result = self.server.exercise.read(match[1])
            if result:
                return self.reply(200, result)
        self.reply(404, {"error": "页面不存在。"})

    def do_POST(self):
        if (
            self.path != "/api/task"
            or self.headers.get("Host") != self.server.host
            or self.headers.get("Origin") != "http://" + self.server.host
            or self.headers.get_content_type() != "application/json"
        ):
            return self.reply(403, {"error": "请从本机演练页面操作。"})
        try:
            size = int(self.headers.get("Content-Length", 0))
            if not 0 < size <= 1024:
                raise ValueError
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict) or not isinstance(data.get("scenario", ""), str):
                raise ValueError
        except ValueError:
            return self.reply(400, {"error": "请检查请求。"})
        self.reply(*self.server.exercise.change(data))


class MonitorServer(ThreadingHTTPServer):
    daemon_threads = False

    def server_close(self):
        super().server_close()
        if hasattr(self, "exercise"):
            self.exercise.owner.close()


def create_server(directory, port=0):
    http = MonitorServer(("127.0.0.1", port), Handler)
    http.host = f"127.0.0.1:{http.server_port}"
    try:
        http.exercise = Exercise(directory)
    except BaseException:
        http.server_close()
        raise
    return http


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8802)
    with create_server(e2.ROOT / ".cache/spikes/e2-monitor", parser.parse_args().port) as server:
        print(f"http://{server.host}/", flush=True)
        server.serve_forever()
