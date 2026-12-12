"""Exercise the scripted E2 task through its isolated browser entry point."""

import json
import sqlite3
from contextlib import closing, contextmanager
from threading import Thread

import pytest


@pytest.fixture
def monitor(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[1] / "scripts/spikes"))
    import e2_monitor

    return e2_monitor


@contextmanager
def running(server):
    with server:
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://{server.host}"
        finally:
            server.shutdown()
            worker.join()


def test_monitor_two_views_cancel_and_restart_preserve_unknown(tmp_path, monitor):
    with monitor.create_server(tmp_path) as server:
        exercise = server.exercise
        initial = exercise.read()
        assert initial["stage"] == "working"
        status, state = exercise.change(dict(initial, action="restart", scenario="unknown"))
        assert status == 200
        assert exercise.change(dict(initial, action="advance"))[0] == 409
        for _ in range(3):
            before = state
            status, state = exercise.change(dict(state, action="advance"))
            assert status == 200
            assert exercise.change(dict(before, action="advance"))[0] == 409
        assert state["unknown"] and state["reserved"] == "0.0084"
        assert state["stage"] == "blocked" and state["draft"] == []
        assert exercise.change(dict(state, action="advance"))[0] == 400
        _, cancelled = exercise.change(dict(state, action="cancel"))
        assert cancelled["stage"] == "cancelled" and cancelled["unknown"]
    with monitor.create_server(tmp_path) as server:
        assert server.exercise.read() == cancelled
        assert server.exercise.provider.calls() == 1


def test_monitor_browser_observe_review_and_block(tmp_path, monitor):
    pw = pytest.importorskip("playwright.sync_api")
    server = monitor.create_server(tmp_path)
    with running(server) as url, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(url)
        advance = page.get_by_role("button", name="执行下一步")
        cancel = page.get_by_role("button", name="取消并保留草稿")
        for n in range(4):
            advance.click()
            pw.expect(page.locator("#progress-label")).to_contain_text(f"{n + 1} / 4")
        pw.expect(page.locator("#stage")).to_have_text("待审阅")
        pw.expect(page.locator("#spent")).to_have_text("¥0.0000")
        pw.expect(page.locator("#steps")).to_contain_text("预计复看 12 帧")
        assert server.exercise.provider.calls() == 0
        pw.expect(page.locator("#draft li").nth(1)).to_contain_text("原片第 5 段")
        pw.expect(page.locator("#draft li").nth(1)).to_contain_text("0.5 倍速")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        cancel.click()
        pw.expect(page.locator("#stage")).to_have_text("已取消")
        page.reload()
        pw.expect(page.locator("#draft li")).to_have_count(5)
        pw.expect(advance).to_be_disabled()
        with closing(sqlite3.connect(tmp_path / "runtime.sqlite")) as db:
            version, rows = db.execute("SELECT version,rows FROM project").fetchone()
            assert version == "v1" and json.loads(rows) == monitor.e2.current_rows()
        for scenario, reason in [
            ("limit", "超出上限"),
            ("conflict", "父版本已变化"),
            ("unknown", "核对账单"),
        ]:
            page.get_by_label("演练场景").select_option(scenario)
            page.get_by_role("button", name="重新演练").click()
            pw.expect(page.locator("#progress-label")).to_contain_text("0 / 4")
            for n in range(3):
                advance.click()
                if n < 2:
                    pw.expect(page.locator("#progress-label")).to_contain_text(f"{n + 1} / 4")
            pw.expect(page.locator("#reason")).to_contain_text(reason)
            pw.expect(page.locator("#progress-label")).to_contain_text("2 / 4")
            pw.expect(advance).to_be_disabled()
            pw.expect(page.locator("#draft li")).to_have_count(0)
        page.get_by_label("查看记录").select_option(index=3)
        pw.expect(page.locator("#draft li")).to_have_count(5)
        pw.expect(page.locator("#pending")).to_contain_text("1 次演练")
        pw.expect(page.locator("#restart")).to_be_disabled()
        page.get_by_label("查看记录").select_option(index=0)
        pw.expect(page.locator("#reserved")).to_have_text("¥0.0084")
        assert page.request.post(url + "/api/task", data={"action": "restart"}).status == 403
        assert server.exercise.provider.calls() == 1
        browser.close()


def test_monitor_reopens_validated_proposal_before_last_step_ack(tmp_path, monitor):
    with monitor.create_server(tmp_path) as server:
        current = server.exercise.read()
        for _ in range(4):
            _, current = server.exercise.change(dict(current, action="advance"))
        with closing(sqlite3.connect(tmp_path / "runtime.sqlite")) as db:
            db.execute("UPDATE step SET observation=NULL WHERE n=3")
            db.commit()
    with monitor.create_server(tmp_path) as server:
        restored = server.exercise.read()
        assert restored["stage"] == "review" and len(restored["steps"]) == 4
        assert restored["draft"] == current["draft"] and server.exercise.provider.calls() == 0
