"""Historical campaign references are advisories, not saved platform selections."""

import hashlib
import json
from urllib.parse import urlsplit
from zipfile import ZipFile

import pytest
from f_mixed_sources import http_json, wait_job
from test_inspection_http import workspace
from test_studio_render_progress_browser import PROJECT, done, seed

pw = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]


def historical_render(root, base, runs):
    rules = {
        "schemaVersion": "campaign-submission-rules-v1",
        "fields": {
            "platforms": [{"value": "douyin", "line": 2, "text": "投稿平台：抖音"}],
            "minDurationSeconds": {"value": 8, "line": 3, "text": "视频时长不少于8秒"},
        },
    }
    brief = {
        "game": "规则对照",
        "contentType": "campaign",
        "platforms": ["bilibili"],
        "targetDuration": 10,
        "objective": "合成录像验收",
        "audience": "新手",
        "tone": "清楚",
        "mandatoryTopics": [],
        "exclude": [],
    }
    plan = done(
        base,
        "plans",
        projectId=PROJECT,
        runIds=[item["runId"] for item in runs],
        brief=brief,
        template="chronological",
        fps=30,
        campaignRules=rules,
        campaignNotes="仅人工核对合成活动。不会发布。",
    )
    state = done(
        base,
        "renders",
        planJobId=plan["jobId"],
        planId="chronological",
        width=320,
        height=180,
        subtitleMode="none",
    )
    path = root / ".cache/workspace/creations/jobs" / plan["jobId"] / "result"
    return state["jobId"], rules, path / "plans.json"


def pick(page, platform):
    return page.get_by_label("平台包", exact=True).get_by_role(
        "checkbox", name=platform, exact=False
    )


def test_historical_platform_conflict_never_silently_switches_a_local_package(
    tmp_path, monkeypatch
):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")
    monkeypatch.setenv("no_proxy", "127.0.0.1,localhost")
    runs = seed(tmp_path)
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        render, rules, plan_file = historical_render(tmp_path, base, runs)
        plan_sha = hashlib.sha256(plan_file.read_bytes()).hexdigest()
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1460, "height": 960})
            page.set_default_timeout(12000)
            unexpected, posts = [], []

            def local_only(route):
                if route.request.url.startswith(base + "/"):
                    route.continue_()
                else:
                    unexpected.append(route.request.url)
                    route.abort()

            page.route("**/*", local_only)
            page.on(
                "request",
                lambda req: posts.append(urlsplit(req.url).path) if req.method == "POST" else None,
            )
            page.goto(f"{base}/studio?project=artifacts%2Fproject&job={render}")
            page.get_by_role("tab", name="发布", exact=True).click()
            pw.expect(page.get_by_label("活动要求核对", exact=True)).to_contain_text(
                "投稿平台：抖音"
            )
            b, d, x = [pick(page, name) for name in ("B站", "抖音", "小红书")]
            pw.expect(b).to_be_checked()
            pw.expect(d).not_to_be_checked()
            pw.expect(page.get_by_label("活动要求核对", exact=True)).to_contain_text(
                "投稿平台 抖音 · 待调整"
            )
            assert not posts
            warning = page.get_by_role("status", name="活动平台差异")
            pw.expect(warning).to_contain_text("不会替你改选")

            with page.expect_response("**/api/creation/publications") as accepted:
                page.get_by_role("button", name="保存发布信息", exact=True).click()
            publication = accepted.value.json()["jobId"]
            assert wait_job(base, publication)["status"] == "completed"
            create = page.get_by_role("button", name="生成平台包", exact=True)
            pw.expect(create).to_be_enabled()
            with page.expect_request(
                lambda req: (
                    req.method == "POST"
                    and urlsplit(req.url).path == "/api/creation/package-batches"
                )
            ) as queued:
                create.click()
            assert [p["Platform"] for p in queued.value.post_data_json["profiles"]] == ["bilibili"]
            measured = page.get_by_label("平台包活动要求", exact=True)
            pw.expect(measured).to_contain_text("平台包实测", timeout=90000)
            pw.expect(measured).to_contain_text("投稿平台 抖音 · 待调整")
            pw.expect(measured).to_contain_text("最短时长 · 待调整")
            all_packages = http_json(
                base, f"/api/creation/jobs/{publication}/packages?projectId=artifacts%2Fproject"
            )["jobs"]
            [pkg] = all_packages
            detail = http_json(base, f"/api/creation/jobs/{pkg['jobId']}/package")
            assert detail["profile"]["Platform"] == "bilibili"
            assert detail["validation"]["facts"]["frames"] == 180
            assert detail["validation"]["facts"]["fps"] == {"numerator": 30, "denominator": 1}
            archive_path = (
                tmp_path / ".cache/workspace/creations/jobs" / pkg["jobId"] / "result/package.zip"
            )
            with ZipFile(archive_path) as archive:
                assert archive.testzip() is None
                assert (
                    json.loads(archive.read("platform.json"))["profile"]["Platform"] == "bilibili"
                )
            page.get_by_text("投稿账号（原型）", exact=True).click()
            pw.expect(page.get_by_text("B站 · 未登录 · 暂未开放连接", exact=False)).to_be_visible()

            # The saved publication stays the same; a deliberate nonmatching
            # local package choice must survive reload, including no selection.
            archive_sha = hashlib.sha256(archive_path.read_bytes()).hexdigest()
            page.goto(f"{base}/studio?project=artifacts%2Fproject&job={publication}")
            pw.expect(b).to_be_checked()
            x.check()
            b.uncheck()
            page.reload()
            pw.expect(pick(page, "小红书")).to_be_checked()
            pw.expect(pick(page, "抖音")).not_to_be_checked()
            pw.expect(pick(page, "B站")).not_to_be_checked()
            pw.expect(warning).to_be_visible()
            pick(page, "小红书").uncheck()
            page.reload()
            for name in ("B站", "抖音", "小红书", "快手"):
                pw.expect(pick(page, name)).not_to_be_checked()
            pw.expect(create).to_be_disabled()
            pw.expect(warning).to_have_count(0)
            assert hashlib.sha256(archive_path.read_bytes()).hexdigest() == archive_sha
            assert hashlib.sha256(plan_file.read_bytes()).hexdigest() == plan_sha
            assert json.loads(plan_file.read_text(encoding="utf-8"))["campaignRules"] == rules
            assert posts == ["/api/creation/publications", "/api/creation/package-batches"]
            assert not unexpected
        finally:
            browser.close()


def test_platform_defaults_for_legacy_or_explicit_requests(tmp_path):
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(base + "/studio")
            assert page.evaluate("""async () => {
                const {initialPlatformSelection: pick} = await import('/assets/studio/publish.js');
                const profiles = ["bilibili", "douyin", "xiaohongshu"];
                return [
                    pick(profiles, ["bilibili","xiaohongshu"], ["douyin"], null),
                    pick(profiles, ["unavailable"], ["douyin"], null),
                    pick(profiles, [], ["douyin"], null),
                    pick(profiles, [], ["unavailable"], null),
                    pick(profiles, [], [], null),
                    pick(profiles, ["douyin"], ["douyin"], ["bilibili"]),
                    pick(profiles, ["douyin"], ["douyin"], []),
                ];
            }""") == [
                ["bilibili", "xiaohongshu"],
                [],
                ["douyin"],
                [],
                ["bilibili"],
                ["bilibili"],
                [],
            ]
        finally:
            browser.close()
