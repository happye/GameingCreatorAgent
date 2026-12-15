"""Real generated media and verified Studio renders; deliberately planted visual observations."""

import asyncio
import shutil
from urllib.parse import urlencode
from uuid import uuid4

import f_mixed_sources as mixed
import pytest

from gamingcreator.ui.creation_jobs import CreationJobs

PROJECT = "artifacts/project"
TOPICS = ["开门", "旋转", "拾取道具", "隐藏结局", "玩法"]
pytestmark = pytest.mark.skipif(not mixed.FFMPEG.is_file(), reason="Project FFmpeg unavailable")


@pytest.fixture
def movies(tmp_path, monkeypatch):
    tools = tmp_path / ".tools/ffmpeg/bin"
    tools.mkdir(parents=True)
    for exe in (mixed.FFMPEG, mixed.FFPROBE):
        shutil.copy(exe, tools / exe.name)
    specs = tuple({**spec, "audio_hz": None, "vfr": False} for spec in mixed.SOURCE_SPECS[:4])
    specs[-1]["facts"] = ("出现隐藏结局", "但是本局未出现隐藏结局")
    monkeypatch.setattr(mixed, "SOURCE_SPECS", specs)
    sources = mixed.write_mixed_sources(tmp_path / "footage", duration=2)
    planted = asyncio.run(mixed.plant_completed_runs(tmp_path / PROJECT, sources))
    jobs = CreationJobs(tmp_path)
    server, thread, base = mixed.start_http(tmp_path)
    try:

        def submit(path, request):
            accepted = mixed.http_json(
                base, "/api/creation/" + path, {"requestId": uuid4().hex, **request}
            )
            state = mixed.wait_job(base, accepted["jobId"])
            assert state["status"] == "completed", state
            return state["jobId"]

        def make(mode):
            plan_id = mode + "-evidence"
            plan = submit(
                "plans",
                {
                    "projectId": PROJECT,
                    "runIds": [r["runId"] for r in planted],
                    "fps": 30,
                    "brief": {
                        "game": "测试",
                        "contentType": mode,
                        "platforms": ["bilibili"],
                        "targetDuration": 12,
                        "objective": "依次介绍",
                        "audience": "新手",
                        "tone": "清楚",
                        "mandatoryTopics": TOPICS,
                        "exclude": [],
                    },
                },
            )
            render = submit(
                "renders", {"planJobId": plan, "planId": plan_id, "width": 320, "height": 180}
            )

            def digest(job):
                return jobs.read(jobs.directory(job) / "status.json")["resultReceiptSha256"]

            return render, {
                "projectId": PROJECT,
                "parentJobId": plan,
                "planId": plan_id,
                "expectedRenderReceiptSha256": digest(render),
                "expectedParentReceiptSha256": digest(plan),
            }

        yield base, jobs, make
    finally:
        mixed.stop_http(server, thread)


def test_real_chapter_cards_reject_wrong_scope_and_apply_as_one_draft(movies):
    pw = pytest.importorskip("playwright.sync_api")
    base, jobs, make = movies
    render, query = make("guide")
    endpoint = f"{base}/api/creation/jobs/{render}/chapter-cards?"
    with pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1400, "height": 980})
            page.set_default_timeout(8000)
            expect = pw.expect
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            for key in query:
                bad = {
                    **query,
                    key: "artifacts/other" if key == "projectId" else "0" * len(query[key]),
                }
                assert 400 <= page.request.get(endpoint + urlencode(bad)).status < 500
            cards = page.request.get(endpoint + urlencode(query))
            assert cards.ok, cards.text()
            assert {c["title"] for c in cards.json()["cards"]} == set(TOPICS[:3]), cards.json()
            page.goto(base + "/studio?" + urlencode({"project": PROJECT, "job": render}))
            page.get_by_role("tab", name="剪辑", exact=True).click()
            panel = page.get_by_role("tab", name="叠加", exact=True)
            panel.click()
            load = page.get_by_role("button", name="查看成片章节")
            apply = page.get_by_role("button", name="添加所选章卡")
            choices = page.locator(".chapter-cards input")
            layers = page.locator(".overlay-row")
            save = page.get_by_role("button", name="保存版本", exact=True)
            load.click()
            expect(choices).to_have_count(3)
            expect(apply).to_be_disabled()
            expect(save).to_be_disabled()
            choices.first.check()
            choices.last.check()
            assets = "**/api/creation/overlay-assets"
            calls = []

            def fail_second(route):
                calls.append(route.request.post_data_json)
                if len(calls) == 2:
                    route.fulfill(status=503, json={"message": "本地登记失败"})
                else:
                    route.continue_()

            # A signed preview is not consent for a changed render. Exercise
            # a real receipt mismatch after the selection, before registration.
            parent_file = jobs.directory(query["parentJobId"]) / "result/plans.json"
            previous = parent_file.read_bytes()
            parent_file.write_bytes(previous + b" ")
            page.route(assets, fail_second)
            apply.click()
            expect(page.locator(".chapter-cards [role=alert]")).to_contain_text("未添加章卡")
            assert not calls
            expect(layers).to_have_count(0)
            parent_file.write_bytes(previous)
            load.click()
            expect(apply).to_be_disabled()
            choices.first.check()
            choices.last.check()
            apply.click()
            expect(page.locator(".chapter-cards [role=alert]")).to_contain_text("未添加章卡")
            assert len(calls) == 2
            expect(layers).to_have_count(0)
            expect(save).to_be_disabled()
            page.unroute(assets, fail_second)
            load.click()
            expect(apply).to_be_disabled()
            choices.first.check()
            choices.last.check()
            apply.click()
            expect(layers).to_have_count(2)
            expect(save).to_be_enabled()
            expect(layers.first).to_contain_text("章节名条")
            added = page.get_by_text("已将 2 张章卡加入草稿", exact=False)
            expect(added).to_be_visible()
            page.get_by_role("button", name="撤销一步", exact=True).click()
            expect(layers).to_have_count(0)
            expect(save).to_be_disabled()
            expect(added).to_have_count(0)
            page.get_by_role("button", name="重做", exact=True).click()
            expect(layers).to_have_count(2)
            with page.expect_response("**/api/creation/revisions") as accepted:
                save.click()
            rev = accepted.value.json()["jobId"]
            assert mixed.wait_job(base, rev)["status"] == "completed"
            editor = mixed.http_json(base, f"/api/creation/jobs/{rev}/edit?planId=guide-evidence")
            rows = editor["overlays"]["items"]
            expected = cards.json()["cards"][::2]
            assert [(r["text"], r["startFrame"], r["endFrame"]) for r in rows] == [
                (c["title"], c["startFrame"], c["endFrame"]) for c in expected
            ]
            assert all(asset["preset"] == "chapter" for asset in editor["overlayAssets"])
            page.goto(base + "/studio?" + urlencode({"project": PROJECT, "job": rev}))
            page.get_by_role("tab", name="剪辑", exact=True).click()
            panel.click()
            expect(layers).to_have_count(2)
            expect(load).to_have_count(0)
            with page.expect_response("**/api/creation/renders") as rerender:
                page.get_by_role("button", name="导出成片", exact=True).click()
            movie = rerender.value.json()["jobId"]
            assert mixed.wait_job(base, movie)["status"] == "completed"
            receipt = jobs.read(jobs.directory(movie) / "result/receipt.json")
            assert receipt["overlays"] == editor["overlays"]
            load.click(timeout=20000)
            expect(choices.first).to_be_disabled()
            expect(choices.nth(1)).to_be_enabled()
            expect(choices.last).to_be_disabled()
            assert not errors
        finally:
            browser.close()


def test_commentary_evidence_is_required_even_after_a_completed_render(movies):
    base, jobs, make = movies
    render, query = make("commentary")
    endpoint = f"{base}/api/creation/jobs/{render}/chapter-cards?" + urlencode(query)
    view = mixed.http_json(base, endpoint.removeprefix(base))
    assert {c["title"] for c in view["cards"]} == set(TOPICS[:3])
    parent = jobs.directory(query["parentJobId"]) / "result/plans.json"
    parent.write_bytes(parent.read_bytes() + b" ")
    from gamingcreator.ui.chapter_cards import chapter_cards

    with pytest.raises(ValueError):
        chapter_cards(jobs, render, query)
