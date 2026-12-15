"""Saved report summaries preserve original metrics and asynchronous identity."""

from copy import deepcopy
from urllib.parse import parse_qs, urlparse

import pytest
from test_inspection_http import workspace


def workflow(identifier="one"):
    return {
        "id": identifier,
        "name": identifier,
        "busy": False,
        "qualityGate": None,
        "attempts": [
            {
                "action": action,
                "status": "finished",
                "attemptId": action,
                "startedAt": "fixture",
                "elapsedMs": 0,
                "files": {name: "saved-sha"},
            }
            for action, name in [
                ("ranking", "benchmark-report.json"),
                ("score", "benchmark-fixed-report.json"),
            ]
        ],
    }


def report(gate=None, status="unverified"):
    return {
        "schemaVersion": 1,
        "qualityGate": gate,
        "qualityStatus": status,
        "scoring": {"schemaVersion": "benchmark-fixed-scoring-v1"},
        "mainMacroUsefulRateAt10": None,
        "mainMinimumUsefulRateAt10": None,
        "queries": [
            {
                "queryId": "q1",
                "text": "<script>原查询</script>",
                "kind": "main",
                "status": "unverified_labels",
                "returnedTop10": 3,
                "usefulRateAt10": None,
            },
            {
                "queryId": "q2",
                "text": "失败查询",
                "kind": "sparse",
                "status": "failed",
                "returnedTop10": None,
                "usefulRateAt10": None,
            },
        ],
    }


def routes(page, base, payload, saved):
    page.route(base + "/api/health", lambda route: route.fulfill(json={}))
    page.route(
        base + "/api/benchmark-workflows",
        lambda route: route.fulfill(
            json={
                "workflows": [
                    {"id": key, "name": key, "createdAt": "fixture"} for key in ["one", "two"]
                ]
            }
        ),
    )
    page.route(
        base + "/api/benchmark-workflow?*",
        lambda route: route.fulfill(
            json={
                **payload,
                "id": parse_qs(urlparse(route.request.url).query)["workflow"][0],
                "name": parse_qs(urlparse(route.request.url).query)["workflow"][0],
            }
        ),
    )
    page.route(base + "/api/benchmark-file?*", lambda route: route.fulfill(json=saved))


@pytest.mark.parametrize("width", [1366, 390])
@pytest.mark.parametrize(
    "gate,status,label",
    [(True, "passed", "通过"), (False, "failed", "未通过"), (None, "unverified", "未验证")],
)
def test_saved_summaries_preserve_null_failure_order_and_links(
    tmp_path, width, gate, status, label
):
    pw = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": width, "height": 900})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            saved = report(gate, status)
            saved["queries"][0]["usefulRateAt10"] = 0.7
            routes(page, base, {**workflow(), "qualityGate": gate}, saved)
            page.goto(base + "/acceptance#one")
            ranking = page.locator("[data-step=ranking] .result-summary")
            score = page.locator("[data-step=score] .result-summary")
            pw.expect(ranking).to_contain_text("原十位排名已保存")
            pw.expect(score).to_contain_text(f"本报告质量状态：{label}")
            badge = {
                True: "本报告检索质量达到门槛",
                False: "本报告未达到质量门槛",
                None: "检索质量尚未验证",
            }
            pw.expect(page.locator("#overall")).to_contain_text(badge[gate])
            assert "门槛" not in ranking.inner_text()
            assert ranking.locator("summary").all_text_contents() == [
                "q1 · <script>原查询</script> · 主查询",
                "q2 · 失败查询 · 少例查询",
            ]
            for item in score.locator("details").all():
                item.locator("summary").click()
            assert "原报告可用率：70%" in score.inner_text()
            assert "原报告可用率：尚未验证" in score.inner_text()
            assert "返回槽位：返回数量未知；查询失败" in score.inner_text()
            assert score.locator("script").count() == 0
            assert (
                page.locator('[data-step=score] a[download="benchmark-fixed-report.json"]').count()
                == 1
            )
            assert page.locator("[data-step=review] .result-summary").count() == 0
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            assert not errors
        finally:
            browser.close()


@pytest.mark.parametrize("bad", ["schema", "scoring", "missing", "http", "unregistered"])
def test_unreadable_report_keeps_original_links(tmp_path, bad):
    pw = pytest.importorskip("playwright.sync_api")
    saved = report()
    if bad == "schema":
        saved["schemaVersion"] = "benchmark-fixed-score-result-v1"
    if bad == "scoring":
        saved["scoring"]["schemaVersion"] = "wrong"
    if bad == "missing":
        del saved["mainMacroUsefulRateAt10"]
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            payload = {**workflow(), "qualityGate": True}
            saved.update(qualityGate=True, qualityStatus="passed")
            if bad == "unregistered":
                payload["attempts"][1]["files"] = {}
            routes(page, base, payload, saved)
            if bad == "http":
                page.route(
                    base + "/api/benchmark-file?*",
                    lambda route: route.fulfill(status=404, json={"message": "missing"}),
                )
            page.goto(base + "/acceptance#one")
            pw.expect(page.locator("[data-step=score] .result-summary")).to_contain_text(
                "结果摘要暂不可读"
            )
            pw.expect(page.locator("#overall")).to_contain_text("检索质量尚未验证")
            assert page.locator(
                '[data-step=score] a[download="benchmark-fixed-report.json"]'
            ).count() == (0 if bad == "unregistered" else 1)
        finally:
            browser.close()


@pytest.mark.parametrize("switch", [False, True])
def test_late_response_cannot_fill_repainted_or_other_workflow(tmp_path, switch):
    pw = pytest.importorskip("playwright.sync_api")
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            routes(page, base, workflow(), report())
            pending = []
            page.route(base + "/api/benchmark-file?*", lambda route: pending.append(route))
            page.goto(base + "/acceptance#one")
            pw.expect(page.locator(".result-summary")).to_have_count(2)
            page.wait_for_function(
                "() => document.querySelector('#status').textContent.includes('已读取')"
            )
            old = page.locator("[data-step=score] .result-summary").element_handle()
            if switch:
                page.locator("#workflow-select").select_option("two")
                pw.expect(page.locator("#current-name")).to_have_text("two")
            else:
                page.locator("#refresh").click()
                page.wait_for_function("old => !old.isConnected", arg=old)
            page.wait_for_function("old => !old.isConnected", arg=old)
            assert len(pending) >= 2
            stale = deepcopy(report(True, "passed"))
            for route in pending[:2]:
                route.fulfill(json=stale)
            page.wait_for_timeout(150)
            assert old.inner_text() == "正在读取已保存的结果摘要…"
            assert "本报告质量状态：通过" not in page.locator("#steps").inner_text()
        finally:
            browser.close()


def _saved_score(manager, identifier, payload):
    """A synthetic archived status only, never a human score or a real benchmark."""
    from test_benchmark_workflow import persist_running_attempt

    from gamingcreator.application.benchmark_preparation import canonical_json
    from gamingcreator.infrastructure.benchmark_review_files import publish_review_bundle

    parent, status, row, _ = persist_running_attempt(manager, identifier)
    name = "benchmark-fixed-report.json"
    files = publish_review_bundle(parent / "output", {name: canonical_json(payload)}, [])
    row.update(action="score", status="finished", qualityGate=payload["qualityGate"], files=files)
    status.write_bytes(canonical_json(row))
    return parent / "output" / name, status


def test_current_gate_verifies_latest_report_without_rewriting_history(tmp_path):
    import json

    from test_benchmark_workflow import persist_running_attempt

    from gamingcreator.application.benchmark_preparation import canonical_json
    from gamingcreator.ui.benchmark_workflow import BenchmarkWorkflows

    manager = BenchmarkWorkflows(tmp_path)
    identifier = manager.create({"name": "合成测试，不是人工验收"})["id"]
    path, status = _saved_score(manager, identifier, report(True, "passed"))
    original = path.read_bytes()
    before = status.read_bytes()
    assert manager.get(identifier)["qualityGate"] is True
    assert manager.catalog()["workflows"][0]["qualityGate"] is None
    path.write_bytes(original + b" ")
    assert manager.get(identifier)["qualityGate"] is None
    path.unlink()
    assert manager.get(identifier)["qualityGate"] is None
    assert status.read_bytes() == before
    path.write_bytes(original)
    status.write_bytes(canonical_json({**json.loads(before), "qualityGate": False}))
    assert manager.get(identifier)["qualityGate"] is None
    status.write_bytes(before)
    assert manager.get(identifier)["qualityGate"] is True
    _, second, row, _ = persist_running_attempt(manager, identifier, "000002-" + "b" * 32)
    row.update(action="score")
    second.write_bytes(canonical_json(row))
    interrupted = manager.get(identifier)
    assert interrupted["attempts"][-1]["status"] == "interrupted"
    assert interrupted["qualityGate"] is None
    row.update(status="failed", exitCode=2)
    second.write_bytes(canonical_json(row))
    assert manager.get(identifier)["qualityGate"] is None
    assert path.read_bytes() == original and status.read_bytes() == before
    manager.close()


def test_real_http_badge_requires_current_hash_checked_score(tmp_path):
    from test_benchmark_workflow import persist_running_attempt

    from gamingcreator.application.benchmark_preparation import canonical_json
    from gamingcreator.ui.benchmark_workflow import BenchmarkWorkflows

    pw = pytest.importorskip("playwright.sync_api")
    manager = BenchmarkWorkflows(tmp_path)
    identifier = manager.create({"name": "合成测试，不是人工验收"})["id"]
    path, _ = _saved_score(manager, identifier, report(True, "passed"))
    original = path.read_bytes()
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(base + "/acceptance#" + identifier)
            banner = page.locator("#overall")
            score = page.locator("[data-step=score] .result-summary")
            pw.expect(banner).to_contain_text("本报告检索质量达到门槛")
            path.write_bytes(original + b" ")
            page.reload()
            pw.expect(score).to_contain_text("结果摘要暂不可读")
            pw.expect(banner).to_contain_text("检索质量尚未验证")
            path.write_bytes(original)
            _, second, row, _ = persist_running_attempt(manager, identifier, "000002-" + "b" * 32)
            row.update(action="score", status="failed", exitCode=2)
            second.write_bytes(canonical_json(row))
            page.reload()
            pw.expect(score).to_contain_text("上次评分仅供历史查阅")
            pw.expect(banner).to_contain_text("检索质量尚未验证")
            assert "本报告质量状态：通过" not in page.locator("#steps").inner_text()
            assert page.locator("#history a[download='benchmark-fixed-report.json']").count() == 1
            assert path.read_bytes() == original
        finally:
            browser.close()
            manager.close()
