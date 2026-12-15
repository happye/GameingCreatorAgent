"""Usage panel must not show stale quota or change local plan after an invalid read."""

import json

import pytest
from test_inspection_http import workspace

from gamingcreator.infrastructure.entitlement_usage import (
    SCHEMA,
    record_preparation_if_new,
    usage_path,
)
from gamingcreator.ui.creation_jobs import CreationJobs

pw = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


@pytest.mark.parametrize("damage", ["ledger", "selection"])
def test_failed_quota_read_hides_stale_usage_and_preserves_local_plan(tmp_path, damage):
    service = CreationJobs(tmp_path)
    service.select_plan("free")
    record_preparation_if_new(service.root, key="prior", seconds=90)
    ledger = usage_path(service.root)
    valid = ledger.read_bytes()
    plan = service.root / "entitlement.json"
    saved = plan.read_bytes()
    damaged = json.dumps({"schemaVersion": SCHEMA, "months": {"2026-11": None}}).encode()
    target, original, message = ledger, valid, "账本损坏"
    if damage == "selection":
        target, original, message = plan, saved, "本机套餐记录无法核对"
        damaged = b'{"plan":"free","plan":"founder"}'
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(base + "/studio")
            page.get_by_role("button", name="套餐与用量", exact=True).click()
            panel = page.get_by_role("region", name="套餐与用量")
            select = panel.get_by_label("本地评估套餐")
            reload = panel.get_by_role("button", name="刷新用量")
            for operation in ("select", "refresh"):
                pw.expect(select).to_have_value("free")
                pw.expect(panel).to_contain_text("1.5 / 60 分钟")
                pw.expect(reload).to_be_enabled()
                target.write_bytes(damaged)
                if operation == "select":
                    select.select_option("creator")
                else:
                    reload.click()
                pw.expect(panel.get_by_role("alert")).to_contain_text("本次用量未知")
                pw.expect(panel.get_by_role("alert")).to_contain_text(message)
                pw.expect(select).to_have_count(0)
                pw.expect(panel.locator(".entitlement-usage")).to_have_count(0)
                assert target.read_bytes() == damaged
                target.write_bytes(original)
                assert ledger.read_bytes() == valid and plan.read_bytes() == saved
                reload.click()
            pw.expect(select).to_have_value("free")
            pw.expect(panel).to_contain_text("1.5 / 60 分钟")
        finally:
            browser.close()
