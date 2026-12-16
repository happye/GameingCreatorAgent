"""Historical campaign references are advisories, not saved platform selections."""

import hashlib
import json
from urllib.parse import urlencode, urlsplit
from zipfile import ZipFile

import pytest
from f_mixed_sources import http_json, wait_job
from test_detail_inspection import refuse_sends
from test_inspection_http import workspace
from test_studio_render_progress_browser import PROJECT, done, seed

from gamingcreator.ui.creation_jobs import CreationJobs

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


def test_campaign_render_reopens_in_its_actual_orientation(tmp_path, monkeypatch):
    note = "人工核对本次活动与音乐权利；内部记号 P044-verify-not-for-package"
    refuse_sends(monkeypatch)
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    runs = seed(tmp_path)
    jobs = CreationJobs(tmp_path)
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            external = []

            def local_only(route):
                if route.request.url.startswith(base + "/"):
                    route.continue_()
                else:
                    external.append(route.request.url)
                    route.abort()

            def open_new(query=None):
                page = browser.new_page(viewport={"width": 1460, "height": 980})
                page.set_default_timeout(12000)
                page.route("**/*", local_only)
                page.goto(base + "/studio?" + urlencode({"project": PROJECT, **(query or {})}))
                return page

            page = open_new()
            page.get_by_role("tab", name="剪辑", exact=True).click()
            brief = page.locator("form.brief")
            pw.expect(brief.locator(".runs input[type=checkbox]")).to_have_count(3)
            for row in brief.locator(".runs input[type=checkbox]").all():
                row.check()
            brief.get_by_label("游戏", exact=True).fill("手动活动回开验证")
            brief.get_by_label("类型", exact=True).select_option("campaign")
            brief.get_by_label("平台", exact=True).select_option("douyin")
            brief.get_by_label("秒数", exact=True).fill("6")
            brief.get_by_label("剪辑结构", exact=True).select_option("chronological")
            page.get_by_text("活动规则备忘（可选）", exact=True).click()
            brief.get_by_label("投稿前要人工核对的事项").fill(note)
            with page.expect_response("**/api/creation/plans") as planned:
                page.get_by_role("button", name="预览剪辑方案", exact=True).click()
            body = planned.value.request.post_data_json
            assert body["campaignNotes"] == note
            assert "campaignRules" not in body
            plan_id = planned.value.json()["jobId"]
            assert wait_job(base, plan_id)["status"] == "completed"
            page.get_by_role("button", name="选用并打开剪辑", exact=True).click()
            page.get_by_role("tab", name="导出", exact=True).click()
            size = page.get_by_role("combobox", name="尺寸", exact=True)
            pw.expect(size).to_have_value("1280,720")
            size.select_option("720,1280")

            def verify_vertical(job):
                state = wait_job(base, job, timeout=100)
                assert state["status"] == "completed"
                assert (state["artifact"]["width"], state["artifact"]["height"]) == (720, 1280)
                receipt = jobs.read(jobs.directory(job) / "result/receipt.json")
                assert (receipt["width"], receipt["height"], receipt["frames"]) == (720, 1280, 180)

            # A real accepted render may finish after the user has chosen the next output size.
            held = []

            def delay_acceptance(route):
                reply = route.fetch()
                held.append((route, reply))
                page.evaluate("window.p044Accepted = true")

            page.route("**/api/creation/renders", delay_acceptance, times=1)
            with page.expect_request("**/api/creation/renders") as queued:
                page.get_by_role("button", name="导出成片", exact=True).click()
            request = queued.value.post_data_json
            assert (request["width"], request["height"]) == (720, 1280)
            page.wait_for_function("() => window.p044Accepted === true")
            size.select_option("1280,720")
            route, reply = held[0]
            original = reply.json()["jobId"]
            route.fulfill(response=reply)
            verify_vertical(original)
            pw.expect(page.get_by_role("link", name="下载 MP4", exact=False)).to_be_visible()
            pw.expect(size).to_have_value("1280,720")
            previous = {
                f: hashlib.sha256(f.read_bytes()).hexdigest()
                for f in (jobs.directory(original) / "result").iterdir()
                if f.is_file()
            }
            page.close()
            reopened = open_new({"job": original})
            reopened.get_by_role("tab", name="剪辑", exact=True).click()
            pw.expect(reopened.get_by_role("link", name="下载 MP4", exact=False)).to_be_visible()
            reopened.get_by_role("tab", name="导出", exact=True).click()
            size = reopened.get_by_role("combobox", name="尺寸", exact=True)
            pw.expect(size).to_have_value("720,1280")
            with reopened.expect_response("**/api/creation/renders") as repeated:
                reopened.get_by_role("button", name="导出成片", exact=True).click()
            request = repeated.value.request.post_data_json
            assert (request["width"], request["height"]) == (720, 1280)
            rerender = repeated.value.json()["jobId"]
            assert rerender != original
            verify_vertical(rerender)
            reopened.close()

            publish = open_new({"job": rerender})
            publish.get_by_role("tab", name="发布", exact=True).click()
            memo = publish.get_by_role("complementary", name="发布信息", exact=True).get_by_label(
                "方案活动备忘", exact=True
            )
            pw.expect(memo).to_contain_text(note)
            with publish.expect_response("**/api/creation/publications") as accepted:
                publish.get_by_role("button", name="保存发布信息", exact=True).click()
            publication = accepted.value.json()["jobId"]
            assert wait_job(base, publication, timeout=90)["status"] == "completed"
            with publish.expect_response("**/api/creation/package-batches") as batch:
                publish.get_by_role("button", name="生成平台包", exact=True).click()
            assert batch.value.status == 202, batch.value.text()
            assert [s["Platform"] for s in batch.value.request.post_data_json["profiles"]] == [
                "douyin"
            ]
            link = publish.get_by_role("link", name="下载平台包（zip）", exact=True)
            pw.expect(link).to_be_visible(timeout=80000)
            publish.evaluate("() => { window.showSaveFilePicker = undefined; }")
            with publish.expect_download() as downloaded:
                link.click()
            archive = downloaded.value.path()
            with ZipFile(archive) as zf:
                assert zf.testzip() is None
                validation = json.loads(zf.read("validation.json"))
                assert validation["publicationEligibility"] == "unverified"
                facts = validation["facts"]
                assert (facts["width"], facts["height"], facts["frames"]) == (720, 1280, 180)
                assert not any(
                    b"P044-verify-not-for-package" in zf.read(n)
                    for n in zf.namelist()
                    if n.endswith((".json", ".txt"))
                )
            assert {f: hashlib.sha256(f.read_bytes()).hexdigest() for f in previous} == previous

            manual = open_new({"job": rerender})
            manual.get_by_role("tab", name="剪辑", exact=True).click()
            pw.expect(manual.get_by_role("link", name="下载 MP4", exact=False)).to_be_visible()
            manual.get_by_role("tab", name="导出", exact=True).click()
            size = manual.get_by_role("combobox", name="尺寸", exact=True)
            pw.expect(size).to_have_value("720,1280")
            size.select_option("1280,720")
            pw.expect(size).to_have_value("1280,720")
            manual.route("**/api/creation/renders", lambda route: route.abort())
            with manual.expect_request("**/api/creation/renders") as submitted:
                manual.get_by_role("button", name="导出成片", exact=True).click()
            assert (
                submitted.value.post_data_json["width"],
                submitted.value.post_data_json["height"],
            ) == (1280, 720)

            # A verified old rule still sets a not-yet-rendered campaign's initial orientation.
            rule = {
                "schemaVersion": "campaign-submission-rules-v1",
                "fields": {"orientation": {"value": "vertical", "line": 1, "text": "竖屏9:16"}},
            }
            old = done(
                base,
                "plans",
                projectId=PROJECT,
                runIds=[r["runId"] for r in runs],
                fps=30,
                template="chronological",
                brief=body["brief"],
                campaignRules=rule,
            )
            legacy = open_new({"job": old["jobId"]})
            legacy.get_by_role("tab", name="剪辑", exact=True).click()
            legacy.get_by_role("tab", name="导出", exact=True).click()
            pw.expect(legacy.get_by_role("combobox", name="尺寸", exact=True)).to_have_value(
                "720,1280"
            )
            assert not external
        finally:
            browser.close()
