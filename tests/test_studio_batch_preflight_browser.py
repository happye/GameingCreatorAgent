"""Batch cost review: actual window-reuse queries and ledger, never a paid POST."""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlsplit

import pytest
from test_analysis_batch_reuse import FRESH, FULL, MIXED, candidates
from test_inspection_http import workspace
from test_material_tasks_http import unknown_attempt

pw = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


def open_batch(page, base, runs, *, select_all=True):
    page.route(
        "**/batch-test",
        lambda route: route.fulfill(body="<main></main>", content_type="text/html"),
    )
    page.goto(base + "/batch-test")
    page.evaluate(
        """async runs => {
        const {h,render}=await import('/assets/vendor/preact.module.js');
        const {BatchAnalysis}=await import('/assets/studio/batch-analysis.js');
        render(h(BatchAnalysis,{project:"project",runs}), document.querySelector('main'));
    }""",
        runs,
    )
    dialog = page.get_by_role("dialog", name="批量分析")
    if select_all:
        dialog.get_by_role("button", name="全选待分析").click()
    return dialog


def test_batch_preflight_full_mixed_zero_and_failed_then_rechecked(tmp_path):
    runs, _ = asyncio.run(candidates(tmp_path))
    db = tmp_path / "project/timeline.sqlite3"
    before = db.read_bytes()
    reads, writes = [], []
    bad = ["unavailable", "project", "runId", "sourceSha256", "matchedWindows", "windows", "old"]

    def guard(route):
        req = route.request
        url = urlsplit(req.url)
        if req.method != "GET":
            writes.append(url.path)
            return route.abort()
        if url.path == "/api/analyze-reuse":
            run = parse_qs(url.query)["run"][0]
            reads.append(run)
            if run == FRESH and bad:
                key = bad.pop(0)
                if key == "unavailable":
                    return route.fulfill(status=503, json={"message": "暂时不可用"})
                payload = route.fetch().json()
                if key == "old":
                    del payload["matchedWindows"]
                else:
                    payload[key] = 2 if key in {"matchedWindows", "windows"} else "0" * 32
                return route.fulfill(json=payload)
        return route.continue_()

    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.route("**/api/**", guard)
            dialog = open_batch(page, base, runs)
            excluded = dialog.get_by_label("未纳入本批的录像")
            review = dialog.get_by_role("button", name="核对所选素材（3）")
            start = dialog.get_by_role("button", name="开始批量分析")
            for _ in range(len(bad)):
                review.click()
                pw.expect(excluded).to_contain_text("无法核对本机复用")
                pw.expect(start).to_have_count(0)
            review.click()
            pw.expect(start).to_be_disabled()
            pw.expect(excluded).to_contain_text("全部 3 窗可在本机复用")
            pw.expect(excluded).to_contain_text("可复用 1 窗，缺 2 窗，共 10 帧次")
            pw.expect(excluded).to_contain_text("¥4.032768")
            excluded.get_by_text("查看缺窗明细").click()
            pw.expect(excluded).to_contain_text("第 2 窗 · 5 帧 · 1.2 至 2.4 秒")
            dialog.get_by_role("checkbox", name="同意分析以上素材，确认合计最高 ¥5.00").check()
            pw.expect(start).to_be_enabled()
            excluded.get_by_role("button", name="打开本机复用").click()
            pw.expect(dialog.get_by_role("button", name="复用已有分析")).to_be_enabled()
            assert reads.count(FULL) == reads.count(FRESH) + 1
            dialog.get_by_role("button", name="返回批量分析").click()
            pw.expect(start).to_have_count(0)
            review.click()
            pw.expect(start).to_be_disabled()
            excluded.get_by_role("button", name="单独核对缺窗").click()
            pw.expect(dialog.get_by_label("单条录像的分析接续")).to_contain_text("¥4.032768")
            assert reads.count(MIXED) == reads.count(FRESH) + 1
            assert not bad and not writes and db.read_bytes() == before
        finally:
            browser.close()


def test_missing_windows_consent_is_scoped_and_stale_quote_is_refused(tmp_path):
    runs, _ = asyncio.run(candidates(tmp_path, partial=True))
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            dialog = open_batch(page, base, runs, select_all=False)
            dialog.locator(f'label[title="{FULL}"] input').check()
            dialog.get_by_role("button", name="核对所选素材（1）").click()
            start = dialog.get_by_role("button", name="开始批量分析")
            agree = dialog.get_by_role("checkbox", name="同意分析以上素材，确认合计最高 ¥4.032768")
            pw.expect(start).to_be_disabled()
            pw.expect(dialog).to_contain_text("只补缺窗 · 2 窗")
            pw.expect(dialog).to_contain_text("可复用 1 窗，缺 2 窗，共 10 帧次")
            agree.check()
            pw.expect(start).to_be_enabled()
            with ThreadPoolExecutor(max_workers=1) as workers:
                workers.submit(unknown_attempt, tmp_path / "project", run_id=FRESH).result()
            with page.expect_response(lambda r: r.url.endswith("/api/analyze-batch")) as result:
                start.click()
            assert result.value.status == 400
            body = result.value.request.post_data_json
            assert body["consent"] and len(body["items"]) == 1
            (item,) = body["items"]
            assert item["confirmedMaxCny"] == "4.032768" and item["runId"] == FULL
            assert len(item["missingQuoteSha256"]) == 64 and "quoteSha256" not in item
            pw.expect(start).to_have_count(0)
            dialog.get_by_role("button", name="核对所选素材（1）").click()
            pw.expect(dialog).to_contain_text("1 次视觉调用费用未确认")
            pw.expect(start).to_have_count(0)
        finally:
            browser.close()
