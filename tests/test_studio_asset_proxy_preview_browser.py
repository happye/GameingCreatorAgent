"""B03: Studio 素材预览只用检查接口里已核过的代理，不自己拼路径。"""

from __future__ import annotations

import hashlib
import json
import threading
from urllib.parse import parse_qs, urlparse

import pytest
from test_benchmark_source_clock_browser import FFMPEG, synthesize
from test_detail_inspection import refuse_sends, seed_project
from test_inspection_http import workspace
from test_preview_clock_align_browser import (
    _seed_from_file,
    plant_playable_proxy,
    seed_playable_project,
)

from gamingcreator.infrastructure import proxy_batch
from gamingcreator.infrastructure.proxy_media import SETTINGS, proxy_directory

expect = pytest.importorskip("playwright.sync_api").expect
pytestmark = pytest.mark.browser


def plant(repository, sha256):
    directory = proxy_directory(repository, sha256)
    directory.mkdir(parents=True)
    body = b"proxy-bytes"
    (directory / "proxy.mp4").write_bytes(body)
    (directory / "receipt.json").write_text(
        json.dumps(
            {
                "schemaVersion": "editing-proxy-receipt-v1",
                "sourceSha256": sha256,
                "settings": SETTINGS,
                "bytes": len(body),
                "proxySha256": hashlib.sha256(body).hexdigest(),
            }
        ),
        encoding="utf-8",
    )


def video_query(page):
    src = page.locator(".viewer video").get_attribute("src") or ""
    return {key: values[0] for key, values in parse_qs(urlparse(src).query).items()}


def test_studio_asset_preview_uses_verified_proxy(tmp_path, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    refuse_sends(monkeypatch)
    _project, bundle, _timeline = seed_playable_project(tmp_path)
    plant_playable_proxy(
        tmp_path, bundle.asset.source_path, bundle.asset.sha256, bundle.asset.duration_us
    )
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"{base}/studio")
            expect(page.locator(".viewer video")).to_be_visible(timeout=20000)
            expect(page.locator("[data-preview-source]")).to_have_text(
                "编辑代理（非原片）", timeout=20000
            )
            expect(page.locator("[data-preview-source]")).to_have_attribute(
                "data-preview-source", "proxy"
            )
            assert video_query(page).get("proxy") == "1"
            whole_source = page.get_by_role("group", name="整段原片预览")
            page.wait_for_function(
                """() => [...document.querySelectorAll('.source-filmstrip button')].length > 1
                    && [...document.querySelectorAll('.source-filmstrip button')].every(
                        tile => tile.querySelector('img')?.naturalWidth)"""
            )
            tiles = whole_source.get_by_role("button")
            expect(tiles.first).to_have_attribute("data-start-us", "0")
            expect(tiles.last).to_have_attribute("data-end-us", str(bundle.asset.duration_us))
            tiles.last.click()
            page.wait_for_function(
                """() => Number(document.querySelector('.asset-timeline .timeline-progress').value)
                    >= Number(document.querySelector('.source-filmstrip button:last-child').dataset.startUs)"""
            )
            assert not errors, errors
        finally:
            browser.close()


def test_studio_asset_preview_stays_on_original_without_proxy(tmp_path, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    refuse_sends(monkeypatch)
    seed_project(tmp_path)
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(f"{base}/studio")
            expect(page.locator(".viewer video")).to_be_visible(timeout=20000)
            expect(page.locator("[data-preview-source]")).to_have_text("原始素材", timeout=20000)
            expect(page.locator("[data-preview-source]")).to_have_attribute(
                "data-preview-source", "original"
            )
            assert "proxy" not in video_query(page)
            assert not errors, errors
        finally:
            browser.close()


def test_studio_builds_proxies_and_retries_only_failed_recording(tmp_path, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    refuse_sends(monkeypatch)
    _project, first, _ = seed_playable_project(tmp_path)
    other_path = tmp_path / "other.mp4"
    synthesize(other_path, "audio_late")
    _project, other, _ = _seed_from_file(
        tmp_path, other_path, run_id="run-2", source_name=other_path.name
    )
    seen = []
    release_first_batch = threading.Event()
    real_make_proxy = proxy_batch.make_proxy

    async def fail_other_once(repository, path, sha, duration, context, tools):
        seen.append(sha)
        if len(seen) == 1 and not release_first_batch.wait(timeout=15):
            raise OSError("测试等待超时")
        if sha == other.asset.sha256 and seen.count(sha) == 1:
            raise OSError("代理任务测试故障")
        return await real_make_proxy(repository, path, sha, duration, context, FFMPEG.parent)

    monkeypatch.setattr(proxy_batch, "make_proxy", fail_other_once)
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            page.goto(f"{base}/studio")
            page.locator(".recording .row").filter(has_text="source.mp4").click()
            expect(page.locator("[data-preview-source]")).to_have_attribute(
                "data-preview-source", "original"
            )
            panel = page.locator(".proxy-batch-tools")
            panel.get_by_text("生成编辑代理", exact=True).click()
            source = panel.get_by_role("checkbox", name=first.asset.source_path.name)
            target = panel.get_by_role("checkbox", name=other.asset.source_path.name)
            source.check()
            target.check()
            with page.expect_response("**/api/make-proxy-batch") as initial:
                panel.get_by_role("button", name="生成选中录像的代理").click()
                page.get_by_role("tab", name="剪辑", exact=True).click()
                expect(panel).to_have_count(0)
                release_first_batch.set()
            assert initial.value.ok
            initial.value.finished()
            assert set(initial.value.request.post_data_json["runs"]) == {"run-1", "run-2"}
            page.get_by_role("tab", name="素材", exact=True).click()
            panel.get_by_text("生成编辑代理", exact=True).click()
            expect(panel.locator('[data-proxy-status="built"]')).to_contain_text("source.mp4")
            expect(panel.locator('[data-proxy-status="failed"]')).to_contain_text(
                "代理任务测试故障"
            )
            expect(page.locator("[data-preview-source]")).to_have_attribute(
                "data-preview-source", "proxy", timeout=20000
            )
            assert video_query(page)["proxy"] == "1"
            expect(panel.get_by_text("代理可用", exact=True)).to_have_count(1)
            with page.expect_response("**/api/make-proxy-batch") as retry:
                panel.get_by_role("button", name="重试失败录像").click()
            assert retry.value.ok
            assert retry.value.request.post_data_json["runs"] == ["run-2"]
            expect(panel.locator('[data-proxy-status="built"]')).to_have_count(2)
            expect(panel.get_by_role("button", name="重试失败录像")).to_have_count(0)
            assert seen.count(first.asset.sha256) == 1 and seen.count(other.asset.sha256) == 2
        finally:
            release_first_batch.set()
            browser.close()


def test_studio_choose_preview_rejects_foreign_and_incomplete_urls(tmp_path, monkeypatch):
    playwright = pytest.importorskip("playwright.sync_api")
    refuse_sends(monkeypatch)
    seed_project(tmp_path)
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            page.goto(f"{base}/studio")
            expect(page.locator(".viewer video")).to_be_visible()
            original = "/api/media?project=p&run=r"
            cases = page.evaluate(
                """async ([original]) => {
                    const api = await import("/assets/studio/api.js");
                    const pick = (offered) => api.choosePreview(original, offered);
                    return {
                        none: pick(null),
                        missingFlag: pick("/api/media?project=p&run=r"),
                        file: pick("file:///C:/proxy.mp4"),
                        foreign: pick("https://evil.example/api/media?project=p&run=r&proxy=1"),
                        otherProject: pick("/api/media?project=other&run=r&proxy=1"),
                        otherRun: pick("/api/media?project=p&run=other&proxy=1"),
                        ok: pick("/api/media?project=p&run=r&proxy=1"),
                    };
                }""",
                [original],
            )
            for key in ("none", "missingFlag", "file", "foreign", "otherProject", "otherRun"):
                assert cases[key]["source"] == "original", key
                assert cases[key]["url"] == original, key
                assert "proxy=1" not in (cases[key]["url"] or "")
            assert cases["ok"]["source"] == "proxy"
            assert cases["ok"]["url"] == "/api/media?project=p&run=r&proxy=1"
        finally:
            browser.close()
