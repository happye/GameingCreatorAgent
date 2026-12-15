"""Batch cost review: actual window-reuse queries and ledger, never a paid POST."""

import asyncio
from dataclasses import replace
from decimal import Decimal
from urllib.parse import parse_qs, urlsplit

import pytest
from test_analysis_reliability import Transport, response, window_variant
from test_analyze import RUN_ID, ScriptedAsr, asr_metadata, asr_result
from test_analyze_v2 import CONFIG, WindowMedia, window_bundle
from test_inspection_http import workspace

from gamingcreator.application.analysis import AnalysisPorts, prepare_media, run_new_analysis
from gamingcreator.application.budget import BudgetLedger
from gamingcreator.application.inputs import PreparedAnalyze
from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004
from gamingcreator.application.providers import ProviderStatus
from gamingcreator.infrastructure.deepseek_vision import (
    DeepSeekVisionProvider,
    vision_prompt_fingerprint,
)
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore

pw = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser
FULL, MIXED, FRESH = (letter * 32 for letter in "abc")


async def candidates(root):
    bundle, project, source = window_bundle(root)
    original = window_variant(bundle, project, RUN_ID)
    config = replace(
        CONFIG,
        vision_prompt_version="phase0-vision-v4",
        vision_prompt_hash=vision_prompt_fingerprint("phase0-vision-v4"),
    )
    transport = Transport([response()] * 3)
    store = await SqliteTimelineStore.open(project)
    prepared = PreparedAnalyze(source, project, config, Decimal(5), None)
    try:
        ports = AnalysisPorts(
            WindowMedia(original),
            ScriptedAsr(asr_result(ProviderStatus.NO_AUDIO)),
            DeepSeekVisionProvider(
                transport,
                BudgetLedger(Decimal(5), 20, 100),
                None,
                store,
                price_snapshot=DEEPSEEK_FLASH_20261004,
            ),
            store,
            lambda request: asr_metadata(),
        )
        await run_new_analysis(prepared, ports, original.asset, project, run_id=RUN_ID)
        assert transport.calls == 3
        for run, changed in [(FULL, ()), (MIXED, (4,)), (FRESH, (4, 8))]:
            variant = window_variant(original, project, run, changed)
            await prepare_media(
                prepared,
                WindowMedia(variant),
                store,
                project,
                run_id=run,
                asset=variant.asset,
                max_image_width=512,
            )
        return [
            {
                "id": run,
                "sourceName": source.name,
                "sourceSha256": original.asset.sha256,
                "preparedPreview": True,
            }
            for run in (FULL, MIXED, FRESH)
        ]
    finally:
        await store.close()


def open_batch(page, base, runs):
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
    dialog.get_by_role("button", name="全选待分析").click()
    return dialog


def test_batch_preflight_full_mixed_zero_and_failed_then_rechecked(tmp_path):
    runs = asyncio.run(candidates(tmp_path))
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
