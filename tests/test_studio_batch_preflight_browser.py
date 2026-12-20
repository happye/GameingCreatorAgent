"""Batch cost review: actual window-reuse queries and ledger, never a paid POST."""

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import parse_qs, urlsplit

import pytest
from test_analysis_batch_reuse import FRESH, FULL, MIXED, candidates, post_batch
from test_analysis_reliability import response
from test_inspection_http import get, workspace
from test_material_tasks_http import unknown_attempt

from gamingcreator.application.asr import LocalAsrSettings
from gamingcreator.infrastructure import analysis_runtime
from gamingcreator.infrastructure.http_transport import HttpResponse

pw = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


def open_batch(page, base, runs, *, select_all=True):
    page.route(
        "**/batch-test",
        lambda route: route.fulfill(body="<main></main>", content_type="text/html"),
    )
    page.goto(base + "/batch-test")
    dialog = mount_batch(page, runs)
    if select_all:
        dialog.get_by_role("button", name="全选待分析").click()
    return dialog


def mount_batch(page, runs):
    page.evaluate(
        """async runs => {
        const {h,render}=await import('/assets/vendor/preact.module.js');
        const {BatchAnalysis}=await import('/assets/studio/batch-analysis.js');
        render(h(BatchAnalysis,{project:"project",runs}), document.querySelector('main'));
    }""",
        runs,
    )
    return page.get_by_role("dialog", name="批量分析")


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
            pw.expect(excluded).to_contain_text("全部 3 段都已分析")
            pw.expect(excluded).to_contain_text(
                "已有 1 段分析结果，还差 2 段。需要发送 10 张采样图"
            )
            pw.expect(excluded).to_contain_text("¥4.032768")
            excluded.get_by_text("查看缺少哪些片段").click()
            pw.expect(excluded).to_contain_text("第 2 段 · 5 张图 · 1.2 至 2.4 秒")
            dialog.get_by_role("checkbox", name="同意分析以上素材，确认合计最高 ¥5.00").check()
            pw.expect(start).to_be_enabled()
            excluded.get_by_role("button", name="打开本机复用").click()
            pw.expect(dialog.get_by_role("button", name="复用已有分析")).to_be_enabled()
            assert reads.count(FULL) == reads.count(FRESH) + 1
            dialog.get_by_role("button", name="返回批量分析").click()
            pw.expect(start).to_have_count(0)
            review.click()
            pw.expect(start).to_be_disabled()
            excluded.get_by_role("button", name="查看待补片段").click()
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
            pw.expect(dialog).to_contain_text("只补 2 段")
            pw.expect(dialog).to_contain_text("已有 1 段分析结果，还差 2 段。需要发送 10 张采样图")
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


def test_unknown_missing_window_reply_cannot_resend_after_refresh(tmp_path, monkeypatch):
    runs, _ = asyncio.run(candidates(tmp_path, partial=True))
    replied = json.loads(response().body)
    del replied["usage"]  # Real response shape, but no usage to verify its cost.
    frames_sent = []

    async def unknown_cost(self, payload, timeout_seconds):
        frames = payload["messages"][1]["content"][1::2]
        frames_sent.append([json.loads(frame["text"])["sourceUs"] for frame in frames])
        return HttpResponse(200, json.dumps(replied).encode())

    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    monkeypatch.setattr(analysis_runtime.HttpxVisionTransport, "post", unknown_cost)
    monkeypatch.setattr(
        analysis_runtime,
        "pinned_asr_settings",
        lambda root: LocalAsrSettings(root, "local", "a" * 40, ()),
    )

    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            dialog = open_batch(page, base, runs, select_all=False)
            dialog.locator(f'label[title="{FULL}"] input').check()
            dialog.get_by_role("button", name="核对所选素材（1）").click()
            dialog.get_by_role("checkbox", name="同意分析以上素材，确认合计最高 ¥4.032768").check()
            with page.expect_response(
                lambda response: response.url.endswith("/api/analyze-batch")
            ) as sent:
                dialog.get_by_role("button", name="开始批量分析").click()
            assert sent.value.status == 202
            original = sent.value.request.post_data_json
            assert len(original["items"][0]["missingQuoteSha256"]) == 64
            pw.expect(dialog.get_by_role("status")).to_contain_text("1 段失败")
            pw.expect(dialog).to_contain_text("1 次费用未确认")

            db = tmp_path / "project" / "timeline.sqlite3"
            saved = db.read_bytes()
            page.reload()
            restored = mount_batch(page, runs)
            pw.expect(restored.get_by_role("status")).to_contain_text("1 段失败")
            pw.expect(restored).to_contain_text("1 次费用未确认")
            restored.get_by_role("button", name="查看接续选项").click()
            task = restored.get_by_label("单条录像的分析接续")
            pw.expect(task).to_contain_text("1 次费用未确认")
            pw.expect(task.get_by_role("button", name="只分析缺少的 2 段")).to_have_count(0)
            pw.expect(task.get_by_role("button", name="开始分析")).to_have_count(0)

            old_item = original["items"][0]
            assert post_batch(base, original)[0] == 400
            raw = json.dumps({**old_item, "project": "project", "consent": True}).encode()
            assert (
                get(
                    base,
                    "/api/analyze-reuse",
                    data=raw,
                    method="POST",
                    headers={"Content-Type": "application/json", "Origin": base},
                )[0]
                == 400
            )  # Same captured missing-only quote, via the single-recording route.
            assert frames_sent == [[1_200_000, 1_500_000, 1_800_000, 2_100_000, 2_400_000]]
            assert db.read_bytes() == saved
        finally:
            browser.close()
