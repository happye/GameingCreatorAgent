"""Material identity, explicit search scope and bounded source playback in the real studio."""

import json
import subprocess
import threading
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from test_creation_jobs import service  # noqa: F401

from gamingcreator.ui.server import create_server


@pytest.fixture
def assets_page(service, monkeypatch, tmp_path, request):  # noqa: F811
    playwright = pytest.importorskip("playwright.sync_api")
    import gamingcreator.ui.server as implementation

    source = tmp_path / "source.mp4"
    ffmpeg = Path(__file__).resolve().parents[1] / ".tools/ffmpeg/bin/ffmpeg.exe"
    subprocess.run(
        [
            str(ffmpeg),
            "-v",
            "error",
            "-nostdin",
            "-n",
            "-f",
            "lavfi",
            "-i",
            "color=c=blue:s=64x48:r=10:d=8",
            "-c:v",
            "libx264",
            "-movflags",
            "+faststart",
            "-fs",
            "1048576",
            str(source),
        ],
        check=True,
        capture_output=True,
        timeout=20,
    )
    kind = getattr(request, "param", None)
    if kind in {"zero", "nonzero", "video_late"}:
        from test_benchmark_source_clock_browser import synthesize

        synthesize(source, kind)
    from test_benchmark_source_clock_browser import probe_source

    from gamingcreator.application.browser_source_clock import build_source_clock, clock_document

    asset = probe_source(source)
    clock = clock_document(build_source_clock(asset))
    media = source.read_bytes()
    runs = [
        {
            "id": identity,
            "sourceName": title,
            "mediaId": f"media-{identity}",
            "sourceSha256": sha * 64,
            "completedEligible": identity != "failed",
            "status": "failed" if identity == "failed" else "completed",
            "durationUs": clock["durationUs"],
            **({"sourceClock": clock} if kind in {"removal", "inventory"} else {}),
        }
        for identity, title, sha in (
            ("a" * 32 if kind == "marks" else "first", "甲游戏PV", "a"),
            ("duplicate", "甲游戏PV", "a"),
            ("failed", "甲游戏PV", "a"),
            ("b" * 32 if kind in {"removal", "marks"} else "second", "乙游戏实机", "b"),
        )
    ]

    async def list_runs(project):
        return {"runs": runs}

    monkeypatch.setattr(implementation, "project_runs_payload", list_runs)
    for port in range(20000, 21000):
        try:
            server = create_server("127.0.0.1", port, service.repository)
            break
        except OSError as error:
            if getattr(error, "winerror", None) != 10048:
                raise
    else:
        raise RuntimeError("No browser-safe local port available")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    posted = []

    def answer(route):
        url = urlsplit(route.request.url)
        if url.path == "/api/media":
            value = route.request.headers.get("range", "")
            start = int(value.split("=", 1)[1].split("-", 1)[0] or "0") if value else 0
            headers = {"Accept-Ranges": "bytes", "Content-Length": str(len(media) - start)}
            if value:
                headers["Content-Range"] = f"bytes {start}-{len(media) - 1}/{len(media)}"
            return route.fulfill(
                status=206 if value else 200,
                body=media[start:],
                content_type="video/mp4",
                headers=headers,
            )
        if url.path == "/api/inspect":
            project, run = (parse_qs(url.query)[key][0] for key in ("project", "run"))
            registered = next(row for row in runs if row["id"] == run)
            event = {
                "eventId": f"{run}:m:event:0",
                "startUs": 300_000 if kind else 2_000_000,
                "endUs": 700_000 if kind else 2_000_000,
                "startTimecode": "00:00:02.000",
                "endTimecode": "00:00:02.000",
                "displayFacts": ["跳跃"],
                "evidenceIds": [],
                "mechanicTags": [],
            }
            if kind in {"zero", "nonzero", "video_late"}:
                event.update(
                    analysisStartUs=300_000,
                    analysisEndUs=700_000,
                    sourceDurationUs=clock["durationUs"],
                )
            if kind == "video_late":
                event.update(
                    startUs=0, endUs=1_000_000, analysisStartUs=600_000, analysisEndUs=700_000
                )
            return route.fulfill(
                json={
                    "runId": run,
                    "timeline": [event],
                    "evidence": [],
                    "media": {
                        "id": registered["mediaId"],
                        "sha256": registered["sourceSha256"],
                        "videoUrl": "/api/media?" + urlencode({"project": project, "run": run}),
                        "durationUs": clock["durationUs"],
                        "sourceClock": None if kind == "unknown" else clock,
                    },
                }
            )
        if url.path == "/api/creation/plans":
            posted.append(json.loads(route.request.post_data))
            return route.fulfill(status=202, json={"jobId": "c" * 32})
        if url.path == "/api/creation/jobs/" + "c" * 32:
            return route.fulfill(
                json={"jobId": "c" * 32, "status": "completed", "kind": "plan", "plans": []}
            )
        return route.continue_()

    try:
        with playwright.sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            page.route("**/api/**", answer)
            page.goto(f"http://127.0.0.1:{server.server_port}/studio")
            yield page, posted
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_project_switch_does_not_inspect_previous_recording(assets_page):
    page, _ = assets_page
    page.route(
        "**/api/projects",
        lambda route: route.fulfill(
            json={
                "projects": [
                    {"path": "artifacts/project", "name": "甲项目"},
                    {"path": "artifacts/other", "name": "乙项目"},
                ]
            }
        ),
    )
    page.route(
        "**/api/runs?*",
        lambda route: (
            route.fulfill(json={"runs": []})
            if parse_qs(urlsplit(route.request.url).query)["project"] == ["artifacts/other"]
            else route.fallback()
        ),
    )
    inspections = []
    page.on(
        "request",
        lambda request: (
            inspections.append(request.url)
            if urlsplit(request.url).path == "/api/inspect"
            else None
        ),
    )
    with page.expect_response(lambda response: "/api/inspect?" in response.url):
        page.reload()
    page.get_by_label("项目", exact=True).select_option("artifacts/other")
    page.get_by_text("所选范围还没有分析完成的录像。", exact=False).wait_for()
    assert [parse_qs(urlsplit(url).query)["project"] for url in inspections] == [
        ["artifacts/project"],
    ]


def test_asset_link_chooses_named_project_and_never_substitutes_a_different_one(assets_page):
    page, _ = assets_page
    expect = pytest.importorskip("playwright.sync_api").expect
    page.route(
        "**/api/projects",
        lambda route: route.fulfill(
            json={
                "projects": [
                    {"path": "artifacts/project", "name": "甲"},
                    {"path": "artifacts/other", "name": "乙"},
                ]
            }
        ),
    )
    picker = page.get_by_label("项目", exact=True)
    url = page.url.split("?")[0]
    page.goto(url + "?project=artifacts%2Fother")
    expect(picker).to_have_value("artifacts/other")
    edit = page.get_by_role("tab", name="剪辑", exact=True)
    edit.click()
    expect(edit).to_have_attribute("aria-selected", "true")
    page.wait_for_function("history.state?.studioArea?.workspace === 'edit'")
    page.reload()
    expect(picker).to_have_value("artifacts/other")
    expect(edit).to_have_attribute("aria-selected", "true")
    page.goto(url + "?project=artifacts%2Fproject")
    expect(picker).to_have_value("artifacts/project")
    expect(page.get_by_role("tab", name="素材", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    page.goto(url + "?project=artifacts%2Fother&project=artifacts%2Fproject")
    expect(page.get_by_text("素材链接的项目不可用", exact=False)).to_be_visible()
    expect(picker).to_have_value("")
    picker.select_option("artifacts/project")
    expect(picker).to_have_value("artifacts/project")
    expect(page).to_have_url(url)


def test_recordings_deduplicate_search_scope_and_keep_selected_ranges(assets_page):
    page, posted = assets_page
    expect = pytest.importorskip("playwright.sync_api").expect
    expect(page.locator(".recording")).to_have_count(2)
    expect(page.get_by_text("分析记录（3）", exact=True)).to_be_visible()
    page.get_by_label("搜索片段").fill("跳跃")
    expect(page.locator(".clip-search .hit")).to_have_count(1)
    page.get_by_label("搜索范围").select_option("all")
    expect(page.locator(".clip-search .hit")).to_have_count(2)
    page.locator(".clip-search .hit").first.get_by_role("button", name="加入片段篮").click()
    expect(page.locator(".basket .section-label")).to_contain_text("3.0 秒")
    page.locator(".basket .hit-main").click()
    expect(page.get_by_label("选段入点")).to_have_value("0.5")
    page.get_by_label("选段入点").fill("0")
    page.get_by_label("选段入点").press("Tab")
    page.get_by_label("选段出点").fill("4")
    page.get_by_label("选段出点").press("Tab")
    expect(page.locator(".basket .section-label")).to_contain_text("4.0 秒")
    page.get_by_role("button", name="用片段篮生成方案").click()
    expect(page.locator(".basket-option input")).to_be_checked()
    expect(page.locator(".brief .runs input")).to_have_count(2)
    page.locator(".brief input.input").first.fill("甲游戏")
    with page.expect_response("**/api/creation/plans"):
        page.get_by_role("button", name="预览剪辑方案").click()
    expect(page.get_by_role("button", name="预览剪辑方案")).to_be_enabled()
    assert posted[0]["clipRanges"] == [
        {"runId": "first", "eventId": "first:m:event:0", "startUs": 0, "endUs": 4_000_000}
    ]


def test_saved_observation_seeks_selected_recording_and_clears_on_switch(assets_page):
    page, _ = assets_page
    expect = pytest.importorskip("playwright.sync_api").expect
    observation = {
        "observationId": "frame1",
        "evidenceId": "ev1",
        "sourceTimeUs": 2_400_000,
        "actors": [
            {
                "actorId": "hero",
                "attributes": [
                    {"kind": "color", "value": "blue", "status": "uncertain"},
                    {
                        "kind": "hair_color",
                        "value": "black",
                        "status": "observed",
                        "partGroup": "head",
                    },
                ],
            }
        ],
    }
    collection = {
        "collectionId": "saved1",
        "collectionSha256": "c" * 64,
        "provenance": {"sourcePayloadVersion": "v1"},
        "observations": [observation],
    }
    response = {
        "runId": "first",
        "mediaId": "media-first",
        "startUs": 500_000,
        "endUs": 3_500_000,
        "collections": [collection],
    }
    endpoint = "**/api/studio/saved-observations?*"
    page.route(endpoint, lambda route: route.fulfill(json=response))
    expect(page.locator(".viewer")).to_have_attribute("data-source-clock", "ready")
    page.locator(".timeline .clip").click()
    panel = page.locator(".saved-observations")
    panel.locator("> summary").click()
    with page.expect_request(endpoint) as lookup:
        panel.get_by_role("button", name="查已有观察").click()
    assert parse_qs(urlsplit(lookup.value.url).query) == {
        "project": ["artifacts/project"],
        "run": ["first"],
        "startUs": ["500000"],
        "endUs": ["3500000"],
    }
    expect(panel).to_contain_text("不确定 · color · blue")
    link = panel.get_by_role("link", name="查看证据图")
    assert parse_qs(urlsplit(link.get_attribute("href")).query)["id"] == ["ev1"]
    panel.get_by_role("button", name="定位原片").click()
    page.wait_for_function(
        "() => Math.abs(document.querySelector('.viewer video').currentTime - 2.4) < 0.05"
    )
    search = panel.locator(".observation-search")
    search.locator("summary").click()
    expect(search.get_by_role("checkbox")).to_have_count(1)
    search.get_by_role("checkbox").check()

    def match(route):
        route.fulfill(
            json={
                "runId": "first",
                "mediaId": "media-first",
                "collectionId": "saved1",
                "collectionSha256": "c" * 64,
                "matchCount": 1,
                "matches": [{"sourceTimeUs": 5700000, "actorId": "other", "evidenceId": "ev2"}],
            }
        )

    path = "**/api/studio/search-observations"
    page.route(path, match)
    with page.expect_request(path) as sent:
        search.get_by_role("button", name="查整个集合").click()
    assert sent.value.post_data_json == {
        "project": "artifacts/project",
        "run": "first",
        "collectionId": "saved1",
        "collectionSha256": "c" * 64,
        "conditions": [{"kind": "hair_color", "value": "black", "partGroup": "head"}],
    }
    search.get_by_role("button", name="回看").click()
    page.wait_for_function(
        "() => Math.abs(document.querySelector('.viewer video').currentTime - 5.7) < 0.05"
    )

    def across(route):
        body = route.request.post_data_json
        number = body.get("page", 1)
        route.fulfill(
            json={
                "runId": "first",
                "mediaId": "media-first",
                "collectionId": "saved1",
                "collectionSha256": "c" * 64,
                "allCollections": body["allCollections"],
                "matchCount": 2,
                "page": number,
                "hasNext": number == 1,
                "snapshot": "e" * 64,
                "matches": [
                    {
                        "collectionId": f"saved{number}",
                        "collectionSha256": ("c" if number == 1 else "d") * 64,
                        "sourceTimeUs": 2_400_000 if number == 1 else 5_700_000,
                        "actorId": f"actor-{number}",
                        "evidenceId": f"ev{number}",
                    }
                ],
            }
        )

    page.route(path, across)
    search.get_by_role("button", name="查本录像全部集合").click()
    search.get_by_role("button", name="下一页").click()
    expect(search).to_contain_text("saved2")
    expect(search.get_by_role("button", name="回看")).to_contain_text("actor-2")
    evidence = search.get_by_role("link", name="核对证据图").get_attribute("href")
    assert parse_qs(urlsplit(evidence).query)["id"] == ["ev2"]
    search.get_by_role("button", name="上一页").click()
    expect(search.get_by_role("button", name="回看")).to_contain_text("actor-1")
    search.get_by_role("checkbox").uncheck()
    expect(search.get_by_role("button", name="回看")).to_have_count(0)
    page.locator(".recording > button.row").filter(has_text="乙游戏实机").click()
    page.locator(".timeline .clip").click()
    expect(panel).not_to_contain_text("saved1")
    expect(panel.locator("a")).to_have_count(0)


@pytest.mark.parametrize("assets_page", ["inventory"], indirect=True)
def test_inventory_respects_recording_selection_and_previews_shared_frames(assets_page):
    page, _ = assets_page
    expect = pytest.importorskip("playwright.sync_api").expect
    endpoint = "**/api/studio/source-inventory"
    shared = {
        "runA": "first",
        "runB": "second",
        "matchedFramesA": 2,
        "aFirstSeconds": 1,
        "aLastSeconds": 2,
        "bFirstSeconds": 4,
        "bLastSeconds": 5,
    }

    def inventory(route):
        ids = route.request.post_data_json["runIds"]
        sources = [
            {
                "runId": run,
                "name": run,
                "durationUs": 8_000_000,
                "byteSize": 1024,
                "video": {"width": 64, "height": 48},
            }
            for run in ids
        ]
        route.fulfill(
            json={
                "runIds": ids,
                "sources": sources,
                "shared": [shared] if len(ids) == 2 else [],
                "duplicates": [],
                "failed": [],
                "notComparable": [],
            }
        )

    page.route(endpoint, inventory)
    panel = page.locator(".source-inventory")
    panel.locator("> summary").click()
    expect(panel.get_by_role("checkbox")).to_have_count(2)
    second = panel.get_by_role("checkbox", name="乙游戏实机")
    second.uncheck()
    scan = panel.get_by_role("button", name="开始本机盘点")
    with page.expect_request(endpoint) as single:
        scan.click()
    assert single.value.post_data_json == {"project": "artifacts/project", "runIds": ["first"]}
    expect(panel.get_by_role("status")).to_contain_text("已读 1 / 1")
    second.check()
    expect(panel.locator(".inventory-report")).to_have_count(0)
    with page.expect_request(endpoint) as both:
        scan.click()
    assert both.value.post_data_json["runIds"] == ["first", "second"]
    for title, run, start in (("乙游戏实机", "second", 4), ("甲游戏PV", "first", 1)):
        panel.get_by_role("button", name=f"回看 {title}").click()
        page.wait_for_function(
            """([run, start]) => {
                const v = document.querySelector('.viewer video');
                return v?.currentSrc && new URL(v.currentSrc).searchParams.get('run') === run
                    && !v.seeking && Math.abs(v.currentTime - start) < 0.35;
            }""",
            arg=[run, start],
        )


@pytest.mark.parametrize("assets_page", ["removal"], indirect=True)
def test_recording_removal_is_project_scoped_and_reversible(assets_page):
    page, posted = assets_page
    expect = pytest.importorskip("playwright.sync_api").expect
    changes = []
    removed = False

    def update(route):
        nonlocal removed
        body = route.request.post_data_json
        changes.append(body)
        if len(changes) == 1:
            return route.fulfill(status=409, json={"message": "素材状态暂时无法保存"})
        removed = body["removed"]
        return route.fulfill(json={"sourceSha256": body["sourceSha256"], "removed": removed})

    def run_list(route):
        response = route.fetch()
        body = response.json()
        if removed:
            for run in body["runs"]:
                if run["sourceSha256"] == "a" * 64:
                    run["removed"] = True
        route.fulfill(status=response.status, json=body)

    page.route("**/api/studio/materials", update)
    page.route("**/api/runs?*", run_list)
    expect(page.locator(".recording")).to_have_count(2)
    expect(page.get_by_role("button", name="分析记录", exact=True)).to_be_visible()
    page.get_by_label("搜索片段").fill("跳跃")
    page.locator(".clip-search .hit").first.get_by_role("button", name="加入片段篮").click()
    page.evaluate(
        """() => {
            const key = "studio-basket-v1";
            const contents = JSON.parse(localStorage.getItem(key));
            const [item] = contents["artifacts/project"];
            Object.assign(item, {kind: "source-range", origin: "画面文字", rangeKey: "saved-range"});
            localStorage.setItem(key, JSON.stringify(contents));
        }"""
    )
    page.reload()
    expect(page.locator(".basket .hit")).to_contain_text("画面文字")
    remove = page.get_by_role("button", name="从项目移除… 甲游戏PV")
    confirm = page.get_by_role("button", name="确认移除")
    remove.click()
    expect(
        page.get_by_text("本地原文件、分析记录和已保存的剪辑会保留。", exact=False)
    ).to_be_visible()
    page.get_by_role("button", name="取消", exact=True).click()
    assert not changes
    remove.click()
    confirm.click()
    expect(page.get_by_text("移除失败：素材状态暂时无法保存")).to_be_visible()
    expect(page.locator(".recording")).to_have_count(2)
    confirm.click()
    expect(page.locator(".recording")).to_have_count(1)
    expect(page.locator(".recording")).to_contain_text("乙游戏实机")
    expect(page.locator(".basket .hit")).to_have_count(1)
    page.get_by_label("搜索范围").select_option("all")
    page.get_by_label("搜索片段").fill("跳跃")
    expect(page.locator(".clip-search .hit")).to_have_count(1)
    expect(page.locator(".clip-search .hit")).to_contain_text("乙游戏实机")
    page.locator(".clip-search .hit").get_by_role("button", name="加入片段篮").click()
    expect(page.locator(".basket .hit")).to_have_count(2)
    page.route(
        "**/api/creation/manual-plans",
        lambda route: route.fulfill(status=409, json={"message": "测试仅核对剪辑请求"}),
    )
    with page.expect_request("**/api/creation/manual-plans") as manual:
        page.get_by_role("button", name="用片段篮直接剪辑").click()
    clips = manual.value.post_data_json["clips"]
    assert [clip["runId"] for clip in clips] == ["b" * 32]
    expect(page.get_by_text("测试仅核对剪辑请求")).to_be_visible()
    page.get_by_role("button", name="用片段篮生成方案").click()
    expect(page.locator(".brief .runs input")).to_have_count(1)
    expect(page.locator(".basket-option input")).to_be_checked()
    page.locator(".brief input.input").first.fill("乙游戏")
    with page.expect_response("**/api/creation/plans"):
        page.get_by_role("button", name="预览剪辑方案").click()
    assert posted[-1]["runIds"] == ["b" * 32]
    page.get_by_role("tab", name="素材").click()
    page.wait_for_function(
        """() => JSON.parse(localStorage.getItem("studio-v1"))?.workspace === "assets" """
    )
    page.reload()
    expect(page.locator(".recording")).to_have_count(1)
    page.get_by_text("已移除素材（1）", exact=True).click()
    page.get_by_role("button", name="恢复 甲游戏PV").click()
    expect(page.locator(".recording")).to_have_count(2)
    expect(page.locator(".basket .hit")).to_have_count(2)
    assert changes == [
        {"project": "artifacts/project", "sourceSha256": "a" * 64, "removed": value}
        for value in (True, True, False)
    ]


def test_source_clip_stops_at_end_replays_and_full_source_can_continue(assets_page):
    page, _ = assets_page
    page.wait_for_function(
        "() => document.querySelector('.viewer .tc').textContent.includes('00:00.000')"
    )
    page.locator(".timeline .clip").click()
    pytest.importorskip("playwright.sync_api").expect(page.get_by_label("选段入点")).to_have_value(
        "0.5"
    )
    video = page.locator(".viewer video")
    page.wait_for_function("() => document.querySelector('.viewer video').readyState >= 2")
    video.evaluate("v => { v.currentTime = 3.4; return v.play(); }")
    page.wait_for_function("() => document.querySelector('.viewer video').paused")
    assert abs(video.evaluate("v => v.currentTime") - 3.5) < 0.12
    page.get_by_role("button", name="播放", exact=True).click()
    page.wait_for_function(
        "() => !document.querySelector('.viewer video').paused && document.querySelector('.viewer video').currentTime < 1.2"
    )
    assert video.evaluate("v => v.currentTime") < 1.2
    page.get_by_role("button", name="查看整段录像").click()
    video.evaluate("v => { v.currentTime = 4; return v.play(); }")
    page.wait_for_function("() => document.querySelector('.viewer video').currentTime > 4.2")
    assert not video.evaluate("v => v.paused")


@pytest.mark.parametrize("assets_page", ["zero", "nonzero"], indirect=True)
def test_asset_clock_maps_marker_bounds_replay_and_keys(assets_page):
    from test_benchmark_source_clock_browser import read_marker

    page, _ = assets_page
    expect = pytest.importorskip("playwright.sync_api").expect
    expect(page.locator(".viewer")).to_have_attribute("data-source-clock", "ready")
    page.locator(".timeline .clip").click()
    video = page.locator(".viewer video")
    expect(page.locator(".viewer .tc").first).to_contain_text("00:00.300")
    page.wait_for_function("() => !document.querySelector('.viewer video').seeking")
    video.evaluate("v => {v.style.width='320px'; v.style.height='180px';}")
    marker, sync = read_marker(video.screenshot())
    assert sync in range(115, 145)
    assert abs(marker - 9) <= 1
    start = video.evaluate("v => v.currentTime")
    page.get_by_role("button", name="播放", exact=True).click()
    page.wait_for_function("() => document.querySelector('.viewer video').paused")
    assert abs(video.evaluate("v => v.currentTime") - start - 0.4) < 0.05
    expect(page.locator(".viewer .tc").first).to_contain_text("00:00.700")
    page.get_by_role("button", name="播放", exact=True).click()
    page.wait_for_function(
        "start => {const v=document.querySelector('.viewer video'); return !v.paused && !v.seeking && v.currentTime < start + 0.2;}",
        arg=start,
    )
    assert video.evaluate("v => v.currentTime") < start + 0.2
    video.evaluate("v => v.pause()")
    page.get_by_role("button", name="查看整段录像").click()
    video.click()
    page.wait_for_function(
        "() => document.querySelector('.viewer video').currentTime > " + str(start + 0.6)
    )
    video.evaluate("v => v.pause()")
    page.keyboard.press("ArrowLeft")
    expect(page.locator(".viewer .tc").first).to_contain_text("00:00.000")
    page.keyboard.press("ArrowRight")
    expect(page.locator(".viewer .tc").first).to_contain_text("00:01.000")


@pytest.mark.parametrize("assets_page", ["unknown"], indirect=True)
def test_unknown_asset_clock_does_not_claim_precise_addressing(assets_page):
    page, _ = assets_page
    expect = pytest.importorskip("playwright.sync_api").expect
    expect(page.get_by_text("无法精确定位片段，可观看整段录像", exact=True)).to_be_visible()
    page.locator(".timeline .clip").click()
    expect(page.get_by_label("预览窗", exact=True)).to_have_attribute(
        "data-source-clock", "unavailable"
    )
    expect(page.get_by_text("片段寻址不可用", exact=True)).to_be_visible()


@pytest.mark.parametrize("assets_page", ["video_late"], indirect=True)
def test_pictureless_head_keeps_selected_end_and_replay_boundaries(assets_page):
    from test_benchmark_source_clock_browser import read_marker

    page, _ = assets_page
    expect = pytest.importorskip("playwright.sync_api").expect
    expect(page.locator(".viewer")).to_have_attribute("data-source-clock", "ready")
    page.locator(".timeline .clip").click()
    expect(page.get_by_label("选段入点")).to_have_value("0")
    expect(page.get_by_label("选段出点")).to_have_value("1")
    video = page.locator(".viewer video")
    video.evaluate("v => {v.style.width='320px'; v.style.height='180px';}")
    page.get_by_role("button", name="播放", exact=True).click()
    page.wait_for_function("() => document.querySelector('.viewer video').paused")
    assert abs(video.evaluate("v => v.currentTime") - 1) < 0.06
    expect(page.locator(".viewer .tc").first).to_contain_text("00:01.000")
    expect(
        page.get_by_text("片段开头无画面，从首个可播放画面开始，仍在选段终点暂停", exact=True)
    ).to_be_visible()
    page.get_by_role("button", name="播放", exact=True).click()
    page.wait_for_function(
        "() => {const v=document.querySelector('.viewer video'); return !v.paused && !v.seeking && v.currentTime >= 0.5 && v.currentTime < 0.8;}"
    )
    video.evaluate("v => v.pause()")
    marker, sync = read_marker(video.screenshot())
    assert 0 <= marker <= 10 and sync in range(115, 145)
    expect(page.get_by_label("选段入点")).to_have_value("0")
    page.get_by_role("button", name="查看整段录像").click()
    video.evaluate("v => {v.currentTime=1.1; return v.play();}")
    page.wait_for_function("() => document.querySelector('.viewer video').currentTime > 1.3")
    assert not video.evaluate("v => v.paused")


def test_cleared_basket_can_be_restored_until_something_new_is_added(assets_page):
    page, _ = assets_page
    expect = pytest.importorskip("playwright.sync_api").expect
    page.get_by_label("搜索片段").fill("跳跃")
    page.get_by_label("搜索范围").select_option("all")
    hits = page.locator(".clip-search .hit")
    expect(hits).to_have_count(2)
    hits.nth(0).get_by_role("button", name="加入片段篮").click()
    hits.nth(1).get_by_role("button", name="加入片段篮").click()
    expect(page.locator(".basket .section-label")).to_contain_text("2 段")
    page.locator(".basket").get_by_role("button", name="清空").click()
    expect(page.locator(".basket .section-label")).to_contain_text("0 段")
    page.reload()
    page.locator(".basket").get_by_role("button", name="恢复").click()
    expect(page.locator(".basket .section-label")).to_contain_text("2 段")
    page.locator(".basket").get_by_role("button", name="清空").click()
    page.get_by_label("搜索片段").fill("跳跃")
    page.get_by_label("搜索范围").select_option("all")
    hits.nth(0).get_by_role("button", name="加入片段篮").click()
    expect(page.locator(".basket").get_by_role("button", name="恢复")).to_have_count(0)


@pytest.mark.parametrize("assets_page", ["marks"], indirect=True)
def test_unadded_marks_survive_reload_by_recording(assets_page):
    page, _ = assets_page
    expect = pytest.importorskip("playwright.sync_api").expect
    panel = page.get_by_label("手动选段", exact=True)
    marks = panel.get_by_label("当前选段标记")
    player = page.locator(".viewer video")

    def seek(seconds):
        player.evaluate(
            """(video, seconds) => new Promise(resolve => {
            video.addEventListener("seeked", resolve, {once: true});
            video.currentTime = seconds;
        })""",
            seconds,
        )

    expect(page.locator(".viewer")).to_have_attribute("data-source-clock", "ready")
    seek(1)
    panel.get_by_role("button", name="设为入点").click()
    expect(marks).to_have_text("入点 00:01.000 · 出点 —")
    page.reload()
    expect(marks).to_have_text("入点 00:01.000 · 出点 —")
    expect(page.locator(".viewer")).to_have_attribute("data-source-clock", "ready")
    seek(3)
    panel.get_by_role("button", name="设为出点").click()
    expect(marks).to_have_text("入点 00:01.000 · 出点 00:03.000")
    page.locator(".recording > button.row").filter(has_text="乙游戏实机").click()
    expect(marks).to_have_text("入点 — · 出点 —")
    page.locator(".recording > button.row").filter(has_text="甲游戏PV").click()
    expect(marks).to_have_text("入点 00:01.000 · 出点 00:03.000")
    page.wait_for_function(
        "() => JSON.parse(localStorage.getItem('studio-v1')).runId === 'a'.repeat(32)"
    )
    page.reload()
    expect(marks).to_have_text("入点 00:01.000 · 出点 00:03.000")
    expect(page.locator(".viewer")).to_have_attribute("data-source-clock", "ready")
    expect(panel.get_by_role("button", name="添加选段")).to_be_enabled()
    panel.get_by_role("button", name="添加选段").click()
    added = panel.get_by_label("手动选段顺序")
    expect(added).to_contain_text("00:01.000 – 00:03.000")
    panel.get_by_role("button", name="清除入点和出点").click()
    page.reload()
    expect(marks).to_have_text("入点 — · 出点 —")
    expect(added).to_contain_text("00:01.000 – 00:03.000")


def test_static_import_requires_matching_source_and_refreshes_selected_range(assets_page):
    page, _ = assets_page
    expect = pytest.importorskip("playwright.sync_api").expect
    page.locator(".timeline .clip").click()
    panel = page.locator(".saved-observations")
    panel.locator("> summary").click()
    panel.get_by_text("导入已有观察包").click()
    upload = panel.get_by_label("选择静态观察包")
    button = panel.get_by_role("button", name="核对并导入")
    expect(button).to_be_disabled()
    posted = []

    def save(route):
        posted.append(route.request.post_data_json)
        route.fulfill(
            json={
                "runId": "first",
                "mediaId": "media-first",
                "collectionId": "saved1",
                "status": "created",
                "observationCount": 1,
            }
        )

    page.route("**/api/studio/import-observations", save)
    page.route(
        "**/api/studio/saved-observations?*",
        lambda route: route.fulfill(
            json={
                "runId": "first",
                "mediaId": "media-first",
                "startUs": 500000,
                "endUs": 3500000,
                "collections": [],
            }
        ),
    )

    def select(sha):
        text = json.dumps(
            dict(
                runId="first", mediaId="media-first", collectionId="saved1", sourceSha256=sha * 64
            ),
            indent=2,
        )
        upload.set_input_files(
            {"name": "look.json", "mimeType": "application/json", "buffer": text.encode()}
        )
        return text

    select("b")
    button.click()
    expect(panel).to_contain_text("与当前录像或分析版本不符")
    assert not posted
    raw = select("a")
    button.click()
    expect(panel).to_contain_text("已导入 · saved1 · 全片 1 条")
    expect(panel).to_contain_text("所选时段没有已保存观察")
    assert posted == [
        dict(project="artifacts/project", run="first", collectionId="saved1", declaration=raw)
    ]


@pytest.fixture
def generation_recording(monkeypatch, tmp_path):
    from fake_vision_transport import FakeVisionTransport
    from test_static_observation_generation import ACTORS_CONTENT, static_reply
    from test_static_observations import create_project

    from gamingcreator.ui import studio_observation_generation

    _, bundle = create_project(tmp_path / "artifacts", run_id="first")
    transport = FakeVisionTransport([static_reply(ACTORS_CONTENT)])
    monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-offline-test")
    monkeypatch.setattr(studio_observation_generation, "HttpxVisionTransport", lambda: transport)
    server = create_server("127.0.0.1", 0, tmp_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with pytest.importorskip("playwright.sync_api").sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            try:
                yield (
                    bundle,
                    transport,
                    browser.new_page(),
                    f"http://127.0.0.1:{server.server_port}/studio",
                )
            finally:
                browser.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


def _open_generation_panel(bundle, page, url, *, with_event=True):
    frame = bundle.images[0].evidence_id
    asset = bundle.asset
    run = {
        "id": "first",
        "mediaId": asset.media_id,
        "sourceName": "录像甲",
        "sourceSha256": asset.sha256,
        "durationUs": asset.duration_us,
        "completedEligible": True,
        "status": "completed",
    }
    page.route("**/api/runs?*", lambda route: route.fulfill(json={"runs": [run]}))
    page.route(
        "**/api/inspect?*",
        lambda route: route.fulfill(
            json={
                "runId": "first",
                "media": {
                    "id": asset.media_id,
                    "sha256": asset.sha256,
                    "durationUs": asset.duration_us,
                    "videoUrl": "/api/media?project=artifacts%2Fproject&run=first",
                },
                "timeline": [
                    dict(
                        eventId="first:m:event:0",
                        startUs=0,
                        endUs=1000000,
                        startTimecode="00:00:00.000",
                        endTimecode="00:00:01.000",
                        displayFacts=["测试"],
                        mechanicTags=[],
                        evidenceIds=[frame],
                    )
                ]
                if with_event
                else [],
                "evidence": [
                    dict(
                        id=frame,
                        kind="image",
                        startUs=100000,
                        url="/api/evidence?project=artifacts%2Fproject&run=first&id=" + frame,
                    )
                ],
            }
        ),
    )
    page.route("**/api/evidence?*", lambda route: route.fulfill(status=204))
    page.goto(url)
    if with_event:
        page.locator(".timeline .clip").click()
    panel = page.locator(".saved-observations")
    panel.locator("> summary").click()
    panel.get_by_text("生成单帧静态观察").click()
    return panel, frame


def test_single_frame_browser_quote_download_dispatch_and_reopen(
    generation_recording, tmp_path, monkeypatch
):
    from test_static_observation_generation import authorization_document

    expect = pytest.importorskip("playwright.sync_api").expect
    bundle, transport, page, url = generation_recording
    panel, frame = _open_generation_panel(bundle, page, url)
    panel.get_by_role("button", name="本机报价").click()
    with page.expect_download() as dl:
        panel.get_by_text("下载提案").click()
    proposal = tmp_path / "download.json"
    dl.value.save_as(proposal)
    assert json.loads(proposal.read_text())["evidenceId"] == frame
    assert not transport.payloads
    send = panel.get_by_role("button", name="发送一次")
    expect(send).to_be_disabled()
    auth = authorization_document(proposal)
    upload = panel.get_by_label("选择独立授权 JSON")
    upload.set_input_files(
        {
            "name": "permission.json",
            "mimeType": "application/json",
            "buffer": json.dumps(auth).encode(),
        }
    )
    expect(panel).to_contain_text("授权上限 ¥0.5")
    expect(send).to_be_disabled()
    confirm = panel.get_by_role("checkbox", name="确认向模型发送这一帧并承担费用")
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    confirm.check()
    send.click()
    expect(panel).to_contain_text("没有有效的 DeepSeek 密钥")
    expect(send).to_have_count(0)
    panel.get_by_role("button", name="仅本机恢复").click()
    expect(panel).to_contain_text("未查到发送记录")
    expect(send).to_be_disabled()
    assert not transport.payloads
    monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-offline-test")
    confirm.check()
    send.click()
    expect(panel).to_contain_text("观察已保存")
    expect(send).to_have_count(0)
    expect(panel).to_contain_text("frame-100000")
    panel, _ = _open_generation_panel(bundle, page, url, with_event=False)
    panel.get_by_role("button", name="本机报价").click()
    panel.get_by_label("选择独立授权 JSON").set_input_files(
        {
            "name": "permission.json",
            "mimeType": "application/json",
            "buffer": json.dumps(auth).encode(),
        }
    )
    panel.get_by_role("button", name="仅本机恢复").click()
    expect(panel).to_contain_text("本次请求模型 0 次")
    assert len(transport.payloads) == 1
