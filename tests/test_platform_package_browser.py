"""Offline platform package browser contracts."""

import copy
import json
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "src/gamingcreator/ui/static"
PUB, RENDER = "b" * 32, "a" * 32


@pytest.mark.parametrize("width", [1366, 390])
def test_package_versions_downloads_refresh_retry_and_stale(width):
    pw = pytest.importorskip("playwright.sync_api")
    profiles = [
        dict(
            Platform=name,
            RuleVersion="local-v1",
            UpdatedAt="2026-10-31",
            Source=dict(kind="local_preset", label="本地设置"),
            Fields=dict(
                video=dict(width=720, height=1280, fit="pad", codec="h264", pixelFormat="yuv420p"),
                cover=dict(width=720, height=1280, fit="pad"),
                limits=dict(
                    maxBytes=None,
                    minDurationMs=None,
                    maxDurationMs=None,
                    titleMaxChars=None,
                    descriptionMaxChars=None,
                    tagMaxCount=None,
                    requiredTags=[],
                ),
            ),
        )
        for name in ["bilibili", "douyin", "kuaishou", "xiaohongshu"]
    ]
    snapshot = dict(
        publicationJobId=PUB,
        publicationReceiptSha256="e" * 64,
        renderJobId=RENDER,
        expectedRenderReceiptSha256="c" * 64,
        fps=30,
        frames=35,
        coverFrame=0,
        title="标题",
        description="简介",
        tags=[],
        videoUrl=f"/api/creation/jobs/{RENDER}/video",
    )
    jobs = {
        PUB: dict(
            jobId=PUB,
            kind="publication",
            status="completed",
            projectId="one",
            createdAt="2026-10-31",
        )
    }
    posts, errors, held = [], [], []
    hold = False
    fail = True
    with pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": width, "height": 1000})
        page.on("pageerror", lambda e: errors.append(str(e)))

        def route(r):
            nonlocal fail
            full = r.request.url.split("http://workspace.test")[1]
            path, _, query = full.partition("?")
            if path == "/creation":
                r.fulfill(
                    body=(STATIC / "creation.html").read_text("utf-8"), content_type="text/html"
                )
            elif path.startswith("/assets/"):
                r.fulfill(
                    body=(STATIC / path.rsplit("/", 1)[1]).read_text("utf-8"),
                    content_type="text/css" if path.endswith("css") else "text/javascript",
                )
            elif path == "/api/projects":
                r.fulfill(json={"projects": [{"path": "one"}, {"path": "two"}]})
            elif path == "/api/creation/music":
                r.fulfill(json={"tracks": []})
            elif path == "/api/creation/voices":
                r.fulfill(json={"voices": [], "licenseStatus": "unknown"})
            elif path == "/api/entitlement":
                r.fulfill(status=404, json={"message": "未模拟"})
            elif path == "/api/enterprise/team":
                r.fulfill(json={"team": None})
            elif path == "/api/enterprise/audit":
                r.fulfill(body="{}", content_type="application/json")
            elif path == "/api/creation/publish":
                assert r.request.method == "GET"
                package_id = query.removeprefix("packageJobId=")
                if package_id == "5" * 32:
                    r.fulfill(status=400, json={"message": "历史记录损坏"})
                    return
                record = {
                    "packageJobId": package_id,
                    "target": "sandbox",
                    "simulation": True,
                    "remoteId": "sandbox-test",
                    "schemaVersion": "sandbox-publish-v1",
                    "state": "submitted",
                    "events": [{"state": "submitted", "at": "2026-01-01T10:00:00"}],
                    "note": "本机历史",
                }
                r.fulfill(json={"records": [record] if package_id == "2" * 32 else []})
            elif path == "/api/creation/platform-profiles":
                r.fulfill(json={"profiles": profiles})
            elif path.startswith("/api/runs"):
                r.fulfill(json={"runs": []})
            elif r.request.method == "POST":
                assert path == "/api/creation/packages"
                body = json.loads(r.request.post_data)
                posts.append(body)
                if fail:
                    fail = False
                    r.fulfill(status=503, json={"error": "稍后重试"})
                    return
                identity = str(len(posts)) * 32
                data = dict(
                    profile=copy.deepcopy(body["profile"]),
                    publicationJobId=PUB,
                    generationStatus="completed",
                    localChecks="fail",
                    publicationEligibility="blocked",
                    validation={
                        "officialRules": "unknown",
                        "limits": "not_configured",
                        "detail": "<img src=x onerror=window.injected=true>",
                    },
                    artifacts={},
                )
                jobs[identity] = dict(
                    jobId=identity,
                    kind="package",
                    status="completed",
                    projectId="one",
                    createdAt="2026-10-31",
                    package=data,
                )
                r.fulfill(status=202, json={"jobId": identity})
            elif path == "/api/creation/jobs" or path.startswith("/api/creation/jobs?"):
                r.fulfill(json={"jobs": list(jobs.values()) if "one" in query else []})
            elif path.endswith("/publication"):
                r.fulfill(json=snapshot)
            elif (
                "/package-files/" in path
                or "/publication-files/" in path
                or path.endswith("/video")
            ):
                r.fulfill(status=204)
            elif hold:
                held.append(r)
            else:
                r.fulfill(json=jobs[path.rsplit("/", 1)[1]])

        page.route("**/*", route)
        try:
            page.goto("http://workspace.test/creation")
            page.locator("#history button").click()
            pw.expect(page.locator("#package-form")).to_be_visible()
            page.locator("#video-width").fill("480")
            page.locator("#max-bytes").fill("1")
            page.locator("#required-tags").fill("中文")
            page.locator("#generate-package").click()
            pw.expect(page.locator("#notice")).to_contain_text("稍后重试")
            page.locator("#generate-package").click()
            pw.expect(page.locator("#package-result")).to_be_visible()
            assert posts[0] == posts[1]
            assert set(posts[1]) == {
                "requestId",
                "publicationJobId",
                "expectedPublicationReceiptSha256",
                "profile",
            }
            assert posts[1]["profile"]["RuleVersion"] != "local-v1"
            pw.expect(page.locator("#package-status")).to_contain_text("未通过")
            pw.expect(page.locator("#package-status")).to_contain_text("仅供测试")
            pw.expect(page.locator("#package-validation")).to_contain_text("未知")
            pw.expect(page.locator("#sandbox-trace")).to_contain_text("本机历史")
            pw.expect(page.locator("#sandbox-publish")).to_have_text("旧模拟记录，仅可查看")
            pw.expect(page.locator("#sandbox-publish")).to_be_disabled()
            assert page.locator("#package-downloads a").count() == 8
            assert page.evaluate("window.injected") is None
            assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
            page.reload()
            pw.expect(page.locator("#video-width")).to_have_value("480")
            assert len(posts) == 2
            page.locator("#package-platform").select_option("douyin")
            pw.expect(page.locator("#video-width")).to_have_value("720")
            page.locator("#generate-package").click()
            pw.expect(
                page.locator("#package-downloads [data-file='package.zip']")
            ).to_have_attribute("href", f"/api/creation/jobs/{'3' * 32}/package-files/package.zip")
            assert jobs["2" * 32]["package"]["profile"]["Fields"]["video"]["width"] == 480
            for name in ["kuaishou", "xiaohongshu"]:
                page.locator("#package-platform").select_option(name)
                page.locator("#generate-package").click()
                pw.expect(
                    page.locator("#package-downloads [data-file='package.zip']")
                ).to_have_attribute(
                    "href", f"/api/creation/jobs/{str(len(posts)) * 32}/package-files/package.zip"
                )
            assert [p["profile"]["Platform"] for p in posts[1:]] == [
                "bilibili",
                "douyin",
                "kuaishou",
                "xiaohongshu",
            ]
            jobs["5" * 32]["package"]["publicationEligibility"] = "unverified"
            page.reload()
            pw.expect(page.locator("#package-status")).to_contain_text("发布资格：未核实")
            pw.expect(page.locator("#sandbox-publish")).to_have_text("重新读取模拟记录")
            page.locator("#sandbox-publish").click()
            pw.expect(page.locator("#package-downloads [role=alert]")).to_contain_text(
                "历史记录损坏"
            )
            assert len(posts) == 5
            page.locator("#history button").nth(1).click()
            pw.expect(page.locator("#video-width")).to_have_value("480")
            assert len(posts) == 5
            hold = True
            page.locator("#refresh").click()
            page.wait_for_timeout(100)
            assert held
            page.locator("#project").select_option("two")
            held[0].fulfill(json=jobs["3" * 32])
            pw.expect(page.locator("#package-result")).to_be_hidden()
            assert len(posts) == 5
            assert not errors
        finally:
            browser.close()


@pytest.mark.browser
def test_studio_refresh_drops_unverifiable_sandbox_success(tmp_path):
    from test_inspection_http import workspace
    from test_sandbox_publish import PACKAGE

    from gamingcreator.infrastructure.sandbox_publisher import SandboxPublisher

    pw = pytest.importorskip("playwright.sync_api")
    publisher = SandboxPublisher(tmp_path)
    row = publisher.submit(PUB, PACKAGE, "sandbox")
    for state in ("submitted", "processing"):
        publisher.advance(row["publishId"], PUB, state, PACKAGE)
    path = publisher.root / (row["publishId"] + ".json")
    good = path.read_bytes()
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.route("**/api/enterprise/review?*", lambda r: r.fulfill(json={"blockers": []}))
            page.goto(base + "/studio")
            page.evaluate(
                """async jobId => {
                const {h,render}=await import('/assets/vendor/preact.module.js');
                const {PackageReview}=await import('/assets/studio/enterprise.js');
                const host=document.createElement("section");document.body.prepend(host);
                render(h(PackageReview,{project:"artifacts/project",pkg:{jobId,localChecks:"pass"}}),
                    host);
            }""",
                PUB,
            )
            box = page.get_by_label("发布包审核", exact=True)
            box.locator("summary").click()
            success = box.get_by_text("本机模拟 · 已完成", exact=True)
            pw.expect(success).to_be_visible()
            damaged = good.replace(b"{", b'{"simulation":false,', 1)
            path.write_bytes(damaged)
            refresh = box.get_by_role("button", name="刷新审核状态")
            refresh.click()
            pw.expect(box.get_by_role("alert")).to_contain_text(
                "无法核对这条本机模拟发布记录。原记录未改动。"
            )
            pw.expect(success).to_have_count(0)
            pw.expect(box.get_by_role("button", name="模拟发布（本机）")).to_be_disabled()
            assert path.read_bytes() == damaged
            path.write_bytes(good)
            refresh.click()
            pw.expect(success).to_be_visible()
            assert path.read_bytes() == good
        finally:
            browser.close()
