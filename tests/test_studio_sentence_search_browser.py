"""The Studio preserves ranked slots and only offers actions for verified clips."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
import test_preview_clock_align_browser as clock_fixture
from test_benchmark_source_clock_browser import synthesize
from test_detail_inspection import refuse_sends
from test_detail_query import publish_v2_fixture
from test_inspection_http import workspace
from test_preview_clock_align_browser import _seed_from_file, seed_playable_project

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser


def test_studio_checks_details_across_recordings_without_a_prior_search(tmp_path, monkeypatch):
    refuse_sends(monkeypatch)
    configuration = clock_fixture.CONFIG
    monkeypatch.setattr(
        clock_fixture,
        "CONFIG",
        replace(
            configuration,
            analysis=replace(
                configuration.analysis,
                schema_version=2,
                price_version="fixture-price-v1",
                vision_prompt_hash="c" * 64,
            ),
        ),
    )
    original_event = clock_fixture.event_fixture

    def include_first_frame(*args, **kwargs):
        event = original_event(*args, **kwargs)
        return replace(event, source_range=replace(event.source_range, start_us=0))

    monkeypatch.setattr(clock_fixture, "event_fixture", include_first_frame)
    first_id, other_id = "a" * 32, "b" * 32
    first, other = tmp_path / "first.mp4", tmp_path / "other.mp4"
    synthesize(first, "zero")
    synthesize(other, "nonzero")
    project, _, timeline = _seed_from_file(tmp_path, first, run_id=first_id, source_name=first.name)
    _seed_from_file(tmp_path, other, run_id=other_id, source_name=other.name)
    publish_v2_fixture(project, timeline)
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            ranked_requests = []
            page.on(
                "request",
                lambda request: (
                    ranked_requests.append(request.url)
                    if request.url.endswith("/api/search-project")
                    else None
                ),
            )
            page.goto(f"{base}/studio")
            search = page.locator(".clip-search")
            search.get_by_label("搜索方式").select_option("detail")
            scope = search.get_by_label("搜索范围")
            scope.select_option("all")
            details = search.locator(".search-detail-check")
            playwright.expect(details).to_contain_text("核对 2 段已完整分析的录像")
            details.get_by_label("细节描述").fill("白发")
            details.get_by_role("button", name="解析细节条件").click()
            details.get_by_label("精分析版本").select_option("v2")
            confirm = details.get_by_role("button", name="确认核对所选录像")
            with page.expect_response("**/api/match-project-details") as pending:
                confirm.click()
            response = pending.value
            assert response.ok
            body = response.request.post_data_json
            assert set(body["runs"]) == {first_id, other_id}
            assert body["status"] == "full" and body["snapshot"] is None and body["limit"] == 10
            report = response.json()
            assert report["paidRequestsSent"] == 0 and report["ordinarySearches"] == 0
            playwright.expect(details.get_by_role("status")).to_have_text(
                "符合 1 · 部分符合 0 · 不符合 0 · 未核验 1"
            )
            hit = details.locator(".hit")
            playwright.expect(hit).to_have_attribute("data-run-id", first_id)
            playwright.expect(hit).to_have_attribute("data-detail-status", "full")
            hit.locator(".hit-main").click()
            playwright.expect(
                page.get_by_label("预览窗").get_by_label("预览进度")
            ).to_have_attribute("min", str(timeline.events[0].source_range.start_us))
            hit.get_by_role("button", name="加入片段篮").click()
            playwright.expect(page.locator(".basket .hit")).to_have_count(1)
            event_check = page.locator(".event-detail-check")
            event_check.get_by_text("核对当前片段的细节", exact=True).click()
            event_check.get_by_label("细节描述").fill("白发")
            event_check.get_by_role("button", name="解析细节条件").click()
            event_check.get_by_label("精分析版本").select_option("v2")
            with page.expect_response("**/api/match-details") as event_pending:
                event_check.get_by_role("button", name="确认核对当前片段").click()
            event_response = event_pending.value
            assert event_response.ok
            event_body = event_response.request.post_data_json
            assert event_body["run"] == first_id and event_body["profile"] == "v2"
            assert event_body["event"] == timeline.events[0].event_id
            playwright.expect(event_check.get_by_role("status")).to_have_text("符合条件")
            playwright.expect(event_check).to_contain_text("有支持 · 发色：白")
            playwright.expect(
                event_check.get_by_role("link", name="查看 0.00 秒证据")
            ).to_have_count(1)
            event_check.get_by_label("精分析版本").select_option("v3")
            event_check.get_by_role("button", name="确认核对当前片段").click()
            playwright.expect(event_check.get_by_role("status")).to_have_text(
                "当前片段没有这个版本的已保存精分析。"
            )
            scope.select_option("current")
            playwright.expect(details).to_contain_text("核对 1 段已完整分析的录像")
            playwright.expect(details.locator(".hit")).to_have_count(0)
            playwright.expect(details.get_by_label("细节描述")).to_have_value("")
            assert ranked_requests == []
        finally:
            browser.close()


def test_studio_sentence_search_keeps_unavailable_ranked_slots(tmp_path, monkeypatch):
    refuse_sends(monkeypatch)
    run_id = "a" * 32
    recording = tmp_path / "search-source.mp4"
    synthesize(recording, "zero")
    project, bundle, timeline = _seed_from_file(tmp_path, recording, run_id=run_id)
    reference = project.relative_to(tmp_path).as_posix()
    source = {
        "runId": run_id,
        "mediaId": bundle.asset.media_id,
        "sourceSha256": bundle.asset.sha256,
        "sourceName": bundle.asset.source_path.name,
    }
    event = timeline.events[0]
    first = {
        **source,
        "rank": 1,
        "candidateId": "verified",
        "eventId": event.event_id,
        "startUs": event.source_range.start_us,
        "endUs": event.source_range.end_us,
    }
    transcript = {
        **first,
        "rank": 2,
        "candidateId": "transcript",
        "eventId": None,
        "startUs": 100_000,
        "endUs": 1_200_000,
        "displayFacts": ["语音：准备进入下一场。"],
    }
    mismatched = {
        **first,
        "rank": 3,
        "candidateId": "mismatched",
        "eventId": "unverified-event",
    }
    posts = []
    detail_posts = []
    delayed = []

    def detail_response(route):
        request = route.request.post_data_json
        detail_posts.append(request)
        result = {
            "schemaVersion": "search-detail-query-v1",
            "project": reference,
            "search": {"searchId": "1" * 32},
            "searchSha256": "2" * 64,
            "refinementProfile": request["profile"],
            "matches": [
                {
                    **{key: row[key] for key in ("rank", "runId", "candidateId", "eventId")},
                    "status": status,
                    "availability": "visual_event" if row["eventId"] else "transcript_only",
                    "match": match,
                }
                for row, status, match in (
                    (first, "full", {"refinementPayloadHash": "3" * 64}),
                    (transcript, "unverified", None),
                    (mismatched, "unverified", {"refinementPayloadHash": None}),
                )
            ],
        }
        if len(detail_posts) == 1:
            route.fulfill(json=result)
        else:
            delayed.append((route, result))

    def respond(route):
        request = route.request.post_data_json
        posts.append(request)
        route.fulfill(
            json={
                "schemaVersion": "project-search-v1",
                "searchId": "1" * 32 if len(posts) == 1 else None,
                "searchSha256": "2" * 64,
                "project": reference,
                "query": request["query"],
                "mode": "hybrid",
                "topK": 10,
                "elapsedMs": 210,
                "sourceValidationMs": 106,
                "embedding": {
                    "elapsed_ms": 80,
                    "execution_details": json.dumps({"memoryPassages": 27}),
                },
                "sources": [{**source, "durationUs": bundle.asset.duration_us}],
                "candidates": [first, transcript, mismatched],
            }
        )

    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            page.route("**/api/search-project", respond)
            page.route("**/api/match-search-details", detail_response)
            page.goto(f"{base}/studio")
            search = page.locator(".clip-search")
            query = search.get_by_role("searchbox")
            query.fill("白色头发")
            playwright.expect(search.locator(".hit-main")).to_have_count(1)
            assert posts == []

            search.get_by_label("搜索方式").select_option("sentence")
            query.fill("想看白发角色")
            search.get_by_role("button", name="一句话搜索", exact=True).click()
            playwright.expect(search.locator(".hit")).to_have_count(3)
            assert posts == [
                {
                    "project": reference,
                    "runs": [run_id],
                    "query": "想看白发角色",
                    "includeCandidateViews": True,
                    "mode": "hybrid",
                    "top": 10,
                }
            ]
            verified = search.locator('[data-rank="1"]')
            playwright.expect(verified).to_have_attribute("data-event-id", event.event_id)
            voice = search.locator('[data-rank="2"]')
            playwright.expect(voice).to_contain_text("仅命中语音转录")
            playwright.expect(voice).to_contain_text("语音：准备进入下一场。")
            unavailable = search.locator('[data-rank="3"]')
            playwright.expect(unavailable).to_contain_text("无法核对这段画面的时间线")
            playwright.expect(unavailable.get_by_role("button")).to_have_count(0)
            details = search.locator(".search-detail-check")
            assert details.get_attribute("open") is None
            details.get_by_text("按细节条件核对", exact=True).click()
            details.get_by_label("细节描述").fill("白发，拿铁")
            details.get_by_role("button", name="解析细节条件").click()
            playwright.expect(details).to_contain_text("未解析：拿铁")
            playwright.expect(details).to_contain_text("已识别为")
            confirm = details.get_by_role("button", name="确认核对已有候选")
            details.get_by_label("精分析版本").select_option("v2")
            playwright.expect(confirm).to_be_disabled()
            assert detail_posts == []
            details.get_by_label("只核对已识别的条件").check()
            confirm.click()
            playwright.expect(verified).to_have_attribute("data-detail-status", "full")
            playwright.expect(verified).to_contain_text("符合条件")
            playwright.expect(voice).to_contain_text("仅有语音，未核验")
            playwright.expect(unavailable).to_contain_text("缺少该版本的精分析")
            assert detail_posts == [
                {
                    "project": reference,
                    "searchId": "1" * 32,
                    "searchSha256": "2" * 64,
                    "profile": "v2",
                    "constraint": {
                        "schemaVersion": "actor-detail-query-schema-v1",
                        "version": "actor-detail-query-v1",
                        "vocabularyVersion": "actor-detail-vocabulary-v1",
                        "actorAll": [{"kind": "hair_color", "partGroup": "hair", "value": "white"}],
                        "environmentAll": [],
                    },
                }
            ]
            verified.get_by_role("button", name="加入片段篮").click()
            playwright.expect(page.locator(".basket .hit")).to_have_count(1)
            search.locator("summary").filter(has_text="本机检索与候选核对").click()
            playwright.expect(
                search.get_by_text("已复用 27 条片段文本向量", exact=False)
            ).to_be_visible()
            review = search.locator(".search-review")
            review.get_by_text("回看前 10 名", exact=True).click()
            playwright.expect(review.locator("[data-review-rank]")).to_have_count(10)
            review_first = review.locator('[data-review-rank="1"]')
            playwright.expect(review_first).to_contain_text("原片 0.100000–0.800000 秒")
            playwright.expect(review.locator('[data-review-rank="2"]')).to_contain_text(
                "原片区间重叠"
            )
            review_unavailable = review.locator('[data-review-rank="3"]')
            playwright.expect(review_unavailable).to_contain_text("与第 1 名同一原片区间")
            playwright.expect(review_unavailable.get_by_role("button")).to_have_count(0)
            playwright.expect(review.locator('[data-review-rank="10"]')).to_have_text(
                "第 10 名 · 缺位"
            )

            review_first.get_by_role("button", name="回看原片").click()
            viewer = page.get_by_label("预览窗")
            progress = viewer.get_by_label("预览进度")
            playwright.expect(progress).to_have_attribute("min", "100000")
            playwright.expect(progress).to_have_attribute("max", "800000")
            review.get_by_label("第 1 名人工判断").select_option("useful")
            review.get_by_label("第 2 名人工判断").select_option("duplicate")
            playwright.expect(review.get_by_role("status")).to_have_text(
                "已判断 2 / 2 · 可用 1 / 10 · 重复 1 · 缺位 7"
            )
            review.get_by_text("记录漏掉的画面", exact=False).first.click()
            review.get_by_label("漏检入点秒").fill("0.5")
            review.get_by_label("漏检出点秒").fill("0.1")
            playwright.expect(review.get_by_role("button", name="核对区间")).to_be_disabled()
            review.get_by_label("漏检出点秒").fill("0.95")
            review.get_by_role("button", name="核对区间").click()
            playwright.expect(progress).to_have_attribute("min", "500000")
            playwright.expect(progress).to_have_attribute("max", "950000")
            review.get_by_label("漏检说明").fill("动作持续至下一帧")
            review.get_by_role("button", name="记录漏检").click()
            with page.expect_download() as download:
                review.get_by_role("button", name="下载本次回看记录").click()
            exported = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
            assert exported["searchAndResolveMs"] >= 0
            assert exported["timing"] == {
                "elapsedMs": 210,
                "sourceValidationMs": 106,
                "embeddingMs": 80,
                "reused": 27,
            }
            assert exported["misses"] == [
                {**source, "startUs": 500_000, "endUs": 950_000, "reason": "动作持续至下一帧"}
            ]
            assert exported["searchId"] == "1" * 32
            assert exported["searchSha256"] == "2" * 64
            assert exported["project"] == reference
            assert exported["query"] == "想看白发角色"
            assert exported["runs"] == [{**source, "durationUs": bundle.asset.duration_us}]
            assert [slot["rank"] for slot in exported["slots"]] == list(range(1, 11))
            assert exported["slots"][0]["candidate"] == {
                **source,
                "candidateId": first["candidateId"],
                "eventId": event.event_id,
                "startUs": first["startUs"],
                "endUs": first["endUs"],
                "kind": "event",
            }
            assert exported["slots"][0]["judgment"] == "useful"
            assert exported["slots"][1]["judgment"] == "duplicate"
            assert exported["slots"][2]["status"] == "unavailable"
            assert exported["slots"][9] == {
                "rank": 10,
                "status": "missing",
                "candidate": None,
                "judgment": None,
            }

            voice.get_by_role("button", name="回看语音转录片段").click()
            playwright.expect(viewer).to_contain_text("仅播放语音转录片段")
            inspector = page.get_by_label("检查器", exact=True).filter(
                has=page.locator(".panel-body")
            )
            playwright.expect(inspector.get_by_role("button", name="加入片段篮")).to_have_count(0)
            page.keyboard.press("b")
            playwright.expect(page.locator(".basket .hit")).to_have_count(1)
            voice.get_by_role("button", name="加入片段篮").click()
            basket = page.locator(".basket")
            playwright.expect(basket.locator(".hit")).to_have_count(2)
            playwright.expect(basket.locator(".hit-main").nth(1)).to_contain_text(
                "语音：准备进入下一场。"
            )
            with page.expect_request("**/api/match-search-details"):
                confirm.click()
            playwright.expect(details.get_by_role("status")).to_have_text("正在核对已保存的细节…")
            assert len(delayed) == 1
            query.fill("另一个查询")
            playwright.expect(search.locator(".hit")).to_have_count(0)
            playwright.expect(review).to_have_count(0)
            playwright.expect(details).to_have_count(0)
            try:
                delayed[0][0].fulfill(json=delayed[0][1])
            except playwright.Error:
                # Unmount may have already closed the request downstream.
                pass
            search.get_by_role("button", name="一句话搜索", exact=True).click()
            playwright.expect(search.locator(".hit")).to_have_count(3)
            playwright.expect(search.locator("[data-detail-status]")).to_have_count(0)
            playwright.expect(review).to_have_count(0)
            assert len(posts) == 2
            page.reload()
            playwright.expect(basket.locator(".hit")).to_have_count(2)
            basket.locator(".hit-main").nth(1).click()
            playwright.expect(viewer).to_contain_text("仅播放语音转录片段")
            playwright.expect(progress).to_have_attribute("min", "100000")
            playwright.expect(progress).to_have_attribute("max", "1200000")
            with page.expect_response("**/api/creation/manual-plans") as started:
                basket.get_by_role("button", name="用片段篮直接剪辑").click()
            assert started.value.ok
            assert started.value.request.post_data_json["clips"] == [
                {
                    "runId": run_id,
                    "sourceSha256": bundle.asset.sha256,
                    "startUs": start_us,
                    "endUs": end_us,
                }
                for start_us, end_us in (
                    (0, min(3_000_000, bundle.asset.duration_us)),
                    (transcript["startUs"], transcript["endUs"]),
                )
            ]
            editor = page.locator('[data-workspace="edit"]')
            timeline = editor.get_by_role("region", name="方案时间轴", exact=True)
            playwright.expect(timeline.locator(".clip")).to_have_count(2, timeout=15000)
        finally:
            browser.close()


def test_studio_all_recordings_review_stays_on_submitted_analysis_versions(tmp_path, monkeypatch):
    refuse_sends(monkeypatch)
    project, first, _ = seed_playable_project(tmp_path)
    _project, variant, _timeline = _seed_from_file(
        tmp_path, first.asset.source_path, run_id="run-alt"
    )
    alternate_video = tmp_path / "other.mp4"
    synthesize(alternate_video, "nonzero")
    _project, other, other_timeline = _seed_from_file(
        tmp_path, alternate_video, run_id="run-other", source_name="other.mp4"
    )
    reference = project.relative_to(tmp_path).as_posix()
    sources = {
        run_id: {
            "runId": run_id,
            "mediaId": asset.media_id,
            "sourceSha256": asset.sha256,
            "sourceName": asset.source_path.name,
            "durationUs": asset.duration_us,
        }
        for run_id, asset in [
            ("run-1", first.asset),
            ("run-alt", variant.asset),
            ("run-other", other.asset),
        ]
    }
    other_event = other_timeline.events[0]
    submitted = []

    def respond(route):
        request = route.request.post_data_json
        submitted.append(request["runs"])
        route.fulfill(
            json={
                "schemaVersion": "project-search-v1",
                "searchId": str(len(submitted)).zfill(32),
                "searchSha256": "2" * 64,
                "project": reference,
                "query": request["query"],
                "mode": "hybrid",
                "topK": 10,
                "sources": [sources[run_id] for run_id in request["runs"]],
                **(
                    {"candidateViews": {"run-other": {"runId": "run-alt"}}}
                    if len(submitted) == 3
                    else {}
                ),
                "candidates": [
                    {
                        **sources["run-other"],
                        "rank": 1,
                        "candidateId": "other",
                        "eventId": other_event.event_id,
                        "startUs": other_event.source_range.start_us,
                        "endUs": other_event.source_range.end_us,
                    },
                    {
                        **sources["run-other"],
                        "rank": 2,
                        "candidateId": "other-transcript",
                        "eventId": None,
                        "startUs": other_event.source_range.start_us,
                        "endUs": other_event.source_range.end_us,
                    },
                ],
            }
        )

    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            page.route("**/api/search-project", respond)
            page.goto(f"{base}/studio")
            versions = page.locator(".recording details")
            versions.locator("summary").click()
            versions.get_by_role("button").nth(1).click()
            search = page.locator(".clip-search")
            search.get_by_label("搜索范围").select_option("all")
            search.get_by_label("搜索方式").select_option("sentence")
            search.get_by_role("searchbox").fill("白发角色")
            submit = search.get_by_role("button", name="一句话搜索", exact=True)
            submit.click()
            review = search.locator(".search-review")
            review.locator("> summary").click()
            assert len(submitted) == 1
            original_runs = submitted[0]
            assert len(original_runs) == 2
            review.get_by_label("第 1 名人工判断").select_option("useful")
            review.get_by_label("第 2 名人工判断").select_option("useful")
            playwright.expect(review.get_by_role("status")).to_contain_text("可用 1 / 10 · 重复 1")
            playwright.expect(review).to_contain_text("与第 1 名重复，保留判断")
            submit.click()
            review.locator("> summary").click()
            review.get_by_role("button", name="恢复上次回看").click()
            assert submitted[1] == original_runs
            playwright.expect(review.get_by_label("第 2 名人工判断")).to_have_value("useful")
            review.get_by_role("button", name="回看原片").first.click()
            playwright.expect(page.get_by_label("预览窗")).to_contain_text("other.mp4")
            playwright.expect(review.get_by_label("第 1 名人工判断")).to_have_value("useful")
            with page.expect_download() as download:
                review.get_by_role("button", name="下载本次回看记录").click()
            export = json.loads(Path(download.value.path()).read_text(encoding="utf-8"))
            assert [run["runId"] for run in export["runs"]] == original_runs
            submit.click()
            playwright.expect(review).to_be_visible()
            assert export["restoredFrom"]["searchId"] == "1".zfill(32)
            assert export["slots"][1]["duplicateOf"] == 1
            assert export["slots"][1]["judgment"] == "useful" and export["useful"] == 1
            assert len(submitted) == 3
            assert set(submitted[2]) != set(original_runs)
            assert set(submitted[2]) & set(original_runs) == {"run-other"}
            review.locator("> summary").click()
            playwright.expect(review).to_contain_text("不能沿用旧判断")
            playwright.expect(review.get_by_role("button", name="恢复上次回看")).to_have_count(0)
            with page.expect_download() as previous:
                review.get_by_role("button", name="下载上次记录").click()
            old = json.loads(Path(previous.value.path()).read_text(encoding="utf-8"))
            assert old["searchId"] == "2".zfill(32) and old["useful"] == 1
            page.once("dialog", lambda dialog: dialog.accept())
            review.get_by_role("button", name="清空本机回看记录").click()
            playwright.expect(review).to_contain_text("已清空")
            # No silent fallback to an unrelated inspection for a mismatched inline preview.
            failed = search.locator('.hit[data-rank="1"]')
            playwright.expect(failed).to_contain_text("无法核对这段画面的时间线")
            playwright.expect(failed.get_by_role("button")).to_have_count(0)
        finally:
            browser.close()
