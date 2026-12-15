"""An explicit local scan, then opt-in, read-only screen text in the rough cut."""

import hashlib
from copy import deepcopy
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from f_mixed_sources import http_json, wait_job
from test_narration_jobs import engine as engine
from test_studio_music_sketches_browser import timed_tone
from test_studio_prepared_ocr_browser import PROJECT, FixtureOCR, pw, synthetic_hud, workspace
from test_studio_script_assembly_browser import open_assembly
from test_studio_script_first_browser import MANUAL_PLAN, NARRATIONS

from gamingcreator.ui.frame_text import frame_text_cache_path

pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
CLUES = "/api/script-text-clues"
REVISIONS = "/api/creation/revisions"


def _scan(page, base):
    page.goto(base + "/studio")
    page.get_by_role("button", name="画面文字", exact=True).click()
    page.get_by_label("识别密度").select_option("full")
    with page.expect_response("**/api/ocr-frames") as completed:
        page.get_by_role("button", name="识别画面文字", exact=True).click()
    assert completed.value.ok


def _preview(page):
    page.get_by_role("tab", name="剪辑", exact=True).click()
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面", exact=True)
    dialog.get_by_label("定稿正文").fill("查看LEVEL 7。")
    dialog.get_by_role("button", name="锁定稿件并找画面").click()
    box = open_assembly(dialog, 2)
    preview = box.get_by_role("button", name="预览自动粗剪")
    review = box.get_by_role("region", name="整片粗剪预览")
    preview.click()
    pw.expect(review).to_contain_text("仅按时长取景")
    box.get_by_label("使用已保存的画面文字线索").check()
    pw.expect(review).not_to_be_visible()
    preview.click()
    pw.expect(review).to_contain_text("画面文字「LEVEL 7」· 0.500 秒")
    return dialog, review


def _reject_forgery(base, request):
    for field, value in (
        ("frameId", "foreign"),
        ("frameUs", 1),
        ("reportSha256", "f" * 64),
        ("frameSha256", "a" * 64),
        ("word", "LEVEL 70"),
        ("index", False),
    ):
        forged = deepcopy(request)
        forged["requestId"] = uuid4().hex
        forged["scriptOrigin"]["screenText"]["witnesses"][0][field] = value
        with pytest.raises(RuntimeError, match="HTTP 400"):
            http_json(base, MANUAL_PLAN, forged)


def test_prepared_text_clue_locked_then_reopened_without_cache(tmp_path, monkeypatch, engine):
    timed_tone(engine, monkeypatch)
    run, bundle = synthetic_hud(tmp_path)
    cache = frame_text_cache_path(tmp_path, tmp_path / PROJECT, run, prepared=True)
    ocr = FixtureOCR()
    monkeypatch.setattr("gamingcreator.ui.server.WindowsOcrEngine", lambda _: ocr)
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.set_default_timeout(10000)
        try:
            _scan(page, base)
            requests = []
            page.on("request", lambda r: requests.append((r.method, urlsplit(r.url).path)))
            dialog, review = _preview(page)
            assert requests.count(("GET", CLUES)) == 1
            assert requests.count(("GET", "/api/evidence")) >= 1
            approve = review.get_by_role("button", name="采用自动粗剪并生成首版")
            original = cache.read_bytes()
            cache.write_bytes(original + b" ")
            with page.expect_response("**/api/script-text-clues?*") as stale:
                approve.click()
            assert stale.value.status == 400
            assert [path for method, path in requests if method == "POST"] == [NARRATIONS]
            cache.write_bytes(original)
            with (
                page.expect_response("**" + MANUAL_PLAN) as accepted,
                page.expect_response("**" + REVISIONS) as version,
            ):
                approve.click()
            saved = version.value.json()["jobId"]
            pw.expect(dialog).not_to_be_visible()
            request = accepted.value.request.post_data_json
            claim = request["scriptOrigin"]
            assert claim["methods"] == ["screenText", "duration"]
            (hit,) = claim["screenText"]["witnesses"]
            image = bundle.images[1]
            assert hit == dict(
                index=0,
                runId=run,
                sourceSha256=bundle.asset.sha256,
                frameId=image.evidence_id,
                frameUs=500000,
                frameSha256=image.sha256,
                reportSha256=hashlib.sha256(original).hexdigest(),
                word="LEVEL 7",
            )
            _reject_forgery(base, request)
            cache.unlink()
            cache.with_name(cache.name + ".sha256").unlink()
            page.goto(f"{base}/studio?project=artifacts%2Fproject&job={saved}")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            page.get_by_text("首版取景记录 · 按稿自动粗剪", exact=True).click()
            pw.expect(page.get_by_text("第 1 镜 · 「LEVEL 7」")).to_contain_text(
                hit["reportSha256"][:10]
            )
            run_data = http_json(base, f"/api/runs?project={PROJECT}")["runs"][0]
            assert not run_data["completedEligible"] and not run_data["searchEligible"]
            assert [path for method, path in requests if method == "POST"] == [
                NARRATIONS,
                MANUAL_PLAN,
                REVISIONS,
            ]
            assert ocr.calls == 1
            page.get_by_role("tab", name="导出", exact=True).click()
            with page.expect_response("**/api/creation/renders") as response:
                page.locator(".export-movie").click()
            render = wait_job(base, response.value.json()["jobId"], 60)
            assert render["status"] == "completed", render.get("error")
        finally:
            browser.close()
