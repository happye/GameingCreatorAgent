"""Real generated media and verified Studio renders; deliberately planted visual observations."""

import asyncio
import shutil
from urllib.parse import urlencode
from uuid import uuid4

import f_mixed_sources as mixed
import pytest
from test_studio_render_progress_browser import done

from gamingcreator.infrastructure.ffmpeg_media import hash_file
from gamingcreator.ui.creation_jobs import CreationJobs

PROJECT = "artifacts/project"
TOPICS = ["开门", "旋转", "拾取道具", "隐藏结局", "玩法"]
pytestmark = pytest.mark.skipif(not mixed.FFMPEG.is_file(), reason="Project FFmpeg unavailable")


@pytest.fixture
def movies(tmp_path, monkeypatch, request):
    tools = tmp_path / ".tools/ffmpeg/bin"
    tools.mkdir(parents=True)
    for exe in (mixed.FFMPEG, mixed.FFPROBE):
        shutil.copy(exe, tools / exe.name)
    specs = tuple({**spec, "audio_hz": None, "vfr": False} for spec in mixed.SOURCE_SPECS[:4])
    first = "技能释放触发隐藏结局" if getattr(request, "param", False) else "出现隐藏结局"
    specs[-1]["facts"] = (first, "但是本局未出现隐藏结局", "角色解锁宝箱")
    if getattr(request, "param", False):
        specs[-1]["tags"] = ("玩法", "额外玩法")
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

        def make(mode, topics=TOPICS):
            plan_id = "showcase" if mode == "feature_showcase" else mode + "-evidence"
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
                        "mandatoryTopics": topics,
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


@pytest.mark.browser
@pytest.mark.parametrize("mode", ["guide", "feature_showcase"])
def test_fresh_drafts_use_only_witnesses_inside_the_rendered_clips(movies, mode):
    pw = pytest.importorskip("playwright.sync_api")
    base, jobs, make = movies
    original, query = make(mode, TOPICS[:3] if mode == "guide" else ["旋转", "开门"])
    original_draft = jobs.publication(original)
    assert "旋转" in original_draft["title"] and "旋转" in original_draft["tags"]
    manual_title = "我的手写攻略：旋转"
    old_publication = done(
        base,
        "publications",
        **{
            key: original_draft[key]
            for key in (
                "renderJobId",
                "expectedRenderReceiptSha256",
                "coverFrame",
                "description",
                "tags",
            )
        },
        title=manual_title,
    )["jobId"]
    protected = [
        *(jobs.directory(old_publication) / "result").iterdir(),
        jobs.directory(original) / "result/receipt.json",
        jobs.directory(query["parentJobId"]) / "result/plans.json",
    ]
    preserved = {path: hash_file(path) for path in protected}
    plan_id = query["planId"]

    def cut_and_render(parent, start_us, end_us):
        editor = mixed.http_json(base, f"/api/creation/jobs/{parent}/edit?planId={plan_id}")
        clips = [
            {
                **{k: row[k] for k in ("clipId", "startUs", "endUs")},
                "speed": row.get("speed", {"numerator": 1, "denominator": 1}),
                "transitionIn": row.get("transitionIn", {"type": "cut", "frames": 0}),
            }
            for row in editor["clips"]
        ]
        motion = [
            index for index, row in enumerate(editor["clips"]) if "旋转" in row["scriptDraft"]
        ]
        (index,) = motion
        clips[index].update(startUs=start_us, endUs=end_us)
        revision = done(
            base,
            "revisions",
            parentJobId=parent,
            planId=plan_id,
            clips=clips,
            expectedParentReceiptSha256=editor["expectedParentReceiptSha256"],
            revisionGuard="new",
        )["jobId"]
        return done(
            base,
            "renders",
            revisionJobId=revision,
            width=320,
            height=180,
        )["jobId"], revision

    retained, retained_edit = cut_and_render(query["parentJobId"], 0, 1_800_000)
    lost, lost_edit = cut_and_render(retained_edit, 500_000, 1_800_000)
    for edit in (retained_edit, lost_edit):
        for path in (jobs.directory(edit) / "result").iterdir():
            if path.is_file():
                preserved[path] = hash_file(path)
    retained_script = mixed.http_json(
        base, f"/api/creation/jobs/{retained_edit}/narration-script?planId={plan_id}"
    )
    assert "旋转" in retained_script["text"]
    jobs.set_name(retained, "本机测试：保留依据")
    jobs.set_name(lost, "本机测试：裁掉依据")
    with pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1400, "height": 980})
            page.goto(base + "/studio?" + urlencode({"project": PROJECT}))
            page.get_by_role("tab", name="发布", exact=True).click()
            for render_job, name, motion_retained, chapters in (
                (
                    retained,
                    "本机测试：保留依据",
                    True,
                    ["00:00 第1步 开门", "00:02 第2步 旋转", "00:03 第3步 拾取道具"],
                ),
                (lost, "本机测试：裁掉依据", False, ["00:00 第1步 开门", "00:03 第2步 拾取道具"]),
            ):
                choice = page.get_by_role("complementary", name="成片列表").get_by_role(
                    "button", name=f"{name} 成片"
                )
                choice.click()
                pw.expect(choice).to_have_attribute("aria-current", "true")
                copy = mixed.http_json(base, f"/api/creation/jobs/{render_job}/publication")
                pw.expect(page.get_by_label("发布预览", exact=True)).to_have_attribute(
                    "src", copy["videoUrl"]
                )
                title = page.locator(".publication-title")
                pw.expect(title).to_have_value(copy["title"])
                assert ("旋转" in title.input_value()) is motion_retained
                assert ("旋转" in copy["tags"]) is motion_retained
                assert ("旋转" in copy["description"]) is motion_retained
                if mode == "guide":
                    assert copy["description"].partition("本期内容：\n")[2].splitlines() == chapters
                else:
                    assert "开门" in copy["tags"] and "开门" in copy["description"]

            script = _local_narration_draft(browser, pw, base, lost_edit, plan_id)
            if mode == "feature_showcase":
                assert script["text"] == "测试玩法速览。开门。"
                for render, titles in ((lost, ["开门"]), (original, ["旋转", "开门"])):
                    page.goto(base + "/studio?" + urlencode({"project": PROJECT, "job": render}))
                    page.get_by_role("tab", name="剪辑", exact=True).click()
                    page.get_by_role("tab", name="叠加", exact=True).click()
                    page.get_by_role("button", name="查看成片章节").click()
                    choices = page.locator(".chapter-cards input")
                    pw.expect(choices).to_have_count(len(titles))
                    for i, name in enumerate(titles):
                        pw.expect(choices.nth(i)).to_have_attribute("aria-label", "章卡：" + name)
                    apply = page.get_by_role("button", name="添加所选章卡")
                    pw.expect(apply).to_be_disabled()
                    pw.expect(page.locator(".overlay-row")).to_have_count(0)
                choices.last.check()
                apply.click()
                pw.expect(page.locator(".overlay-row")).to_have_count(1)
            else:
                assert script["text"] == "第1步，开门。第2步，拾取道具。"
                editor = mixed.http_json(
                    base, f"/api/creation/jobs/{lost_edit}/edit?planId={plan_id}"
                )
                assert [(line["clipId"], line["outputStartFrame"]) for line in script["lines"]] == [
                    (editor["clips"][0]["clipId"], 0),
                    (editor["clips"][2]["clipId"], 99),
                ]
        finally:
            browser.close()
    assert jobs.publication(old_publication)["title"] == manual_title
    assert {path: hash_file(path) for path in preserved} == preserved


@pytest.mark.browser
def test_current_guide_steps_follow_retained_evidence_through_preview_and_save(movies):
    pw = pytest.importorskip("playwright.sync_api")
    base, jobs, make = movies
    original, query = make("guide", TOPICS[:3])
    parent, plan = query["parentJobId"], query["planId"]
    protected = [
        jobs.directory(parent) / "result/plans.json",
        jobs.directory(original) / "result/receipt.json",
    ]
    previous = {path: hash_file(path) for path in protected}

    with pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1400, "height": 980})
            page.route(
                "**/*",
                lambda route: (
                    route.continue_() if route.request.url.startswith(base + "/") else route.abort()
                ),
            )
            clips = page.locator(".track.program button.clip")
            inspector = page.get_by_label("镜头编辑")
            description = inspector.locator(".field .v").first

            def open_edit(job):
                page.goto(base + "/studio?" + urlencode({"project": PROJECT, "job": job}))
                page.get_by_role("tab", name="剪辑", exact=True).click()
                pw.expect(clips).to_have_count(3)

            def trim():
                point = inspector.get_by_label("入点", exact=True)
                point.fill("0.50")
                point.press("Tab")
                pw.expect(description).to_contain_text("原观察 · 当前区间未保留完整步骤依据")
                pw.expect(description).to_contain_text("空中旋转")
                assert "第2步" not in description.inner_text()

            open_edit(parent)
            clips.nth(1).click()
            pw.expect(description).to_contain_text("第2步 · 旋转")
            trim()
            assert "未保留完整步骤依据" in clips.nth(1).get_attribute("title")
            assert "第2步 · 拾取道具" in clips.nth(2).get_attribute("title")

            page.get_by_role("button", name="撤销一步", exact=True).click()
            pw.expect(description).to_contain_text("第2步 · 旋转")
            page.get_by_role("button", name="重做", exact=True).click()
            pw.expect(description).to_contain_text("未保留完整步骤依据")
            with page.expect_response("**/api/creation/revisions") as saved:
                page.get_by_role("button", name="保存版本", exact=True).click()
            revision = saved.value.json()["jobId"]
            assert mixed.wait_job(base, revision)["status"] == "completed"

            open_edit(revision)
            clips.nth(1).click()
            pw.expect(description).to_contain_text("未保留完整步骤依据")
            pw.expect(description).to_contain_text("空中旋转")
            pw.expect(inspector.get_by_label("入点", exact=True)).to_have_value("0.50")
            clips.nth(2).click()
            pw.expect(description).to_contain_text("第2步 · 拾取道具")
            with page.expect_response("**/api/creation/renders") as rendered:
                page.get_by_role("button", name="导出成片", exact=True).click()
            render = rendered.value.json()["jobId"]
            assert mixed.wait_job(base, render)["status"] == "completed"

            open_edit(revision)
            clips.nth(1).click()
            page.get_by_role("button", name="替换这段画面", exact=True).click()
            candidates = page.locator(".replace-picker .hit").filter(has_text="角色解锁宝箱")
            candidates.get_by_role("button", name="换成这段", exact=True).click()
            pw.expect(description).to_contain_text("角色解锁宝箱")
            assert (
                "第2步" not in description.inner_text()
                and "空中旋转" not in description.inner_text()
            )
            assert "第2步 · 拾取道具" in clips.nth(2).get_attribute("title")
        finally:
            browser.close()

    script = mixed.http_json(base, f"/api/creation/jobs/{revision}/narration-script?planId={plan}")
    assert script["text"] == "第1步，开门。第2步，拾取道具。"
    copy = mixed.http_json(base, f"/api/creation/jobs/{render}/publication")
    assert copy["description"].partition("本期内容：\n")[2].splitlines() == [
        "00:00 第1步 开门",
        "00:03 第2步 拾取道具",
    ]
    assert {path: hash_file(path) for path in protected} == previous


def _local_narration_draft(browser, pw, base, edit, plan_id):
    rejected = []

    def local_template_only(route):
        request = route.request
        if not request.url.startswith(base + "/") or request.method not in ("GET", "HEAD"):
            rejected.append((request.method, request.url))
            return route.abort()
        if request.url == base + "/api/creation/reasoning/config":
            return route.fulfill(json={"available": False})
        return route.continue_()

    narration = browser.new_page(viewport={"width": 1400, "height": 980})
    try:
        narration.route("**/*", local_template_only)
        narration.goto(base + "/studio?" + urlencode({"project": PROJECT, "job": edit}))
        narration.get_by_role("tab", name="剪辑", exact=True).click()
        narration.get_by_role("tab", name="声音", exact=True).click()
        endpoint = f"**/api/creation/jobs/{edit}/narration-script?planId={plan_id}"
        with narration.expect_response(endpoint) as reply:
            narration.get_by_role("button", name="AI 编写", exact=True).click()
        script = reply.value.json()
        pw.expect(narration.get_by_label("旁白稿", exact=True)).to_have_value(script["text"])
        assert not rejected
        return script
    finally:
        narration.close()


@pytest.mark.browser
def test_fresh_guide_drafts_keep_independent_topic_from_conflicted_event(movies):
    pw = pytest.importorskip("playwright.sync_api")
    base, jobs, make = movies
    topics = ["隐藏结局", "解锁宝箱", "开门", "旋转", "拾取道具"]
    render, query = make("guide", topics)
    parent, plan_id = query["parentJobId"], query["planId"]
    editor = mixed.http_json(base, f"/api/creation/jobs/{parent}/edit?planId={plan_id}")
    first = editor["clips"][-1]
    assert set(first["guideStep"].split("、")) == set(topics[:2])
    assert first["guideStepEvidence"]["label"] == "解锁宝箱"
    # Put the mixed observation first so it fits in the spoken length budget.
    rows = [first, *editor["clips"][:-1]]
    edited = done(
        base,
        "revisions",
        parentJobId=parent,
        planId=plan_id,
        clips=[
            {
                **{key: row[key] for key in ("clipId", "startUs", "endUs")},
                "speed": {"numerator": 1, "denominator": 1},
                "transitionIn": {"type": "cut", "frames": 0},
            }
            for row in rows
        ],
        expectedParentReceiptSha256=editor["expectedParentReceiptSha256"],
        revisionGuard="new",
    )["jobId"]
    output = done(base, "renders", revisionJobId=edited, width=320, height=180)["jobId"]
    protected = [
        jobs.repository / PROJECT / "timeline.sqlite3",
        jobs.directory(parent) / "result/plans.json",
        jobs.directory(render) / "result/receipt.json",
        jobs.directory(render) / "result/video.mp4",
        jobs.directory(edited) / "result/receipt.json",
        jobs.directory(output) / "result/receipt.json",
    ]
    preserved = {path: hash_file(path) for path in protected}
    draft = mixed.http_json(base, f"/api/creation/jobs/{output}/publication")
    assert "隐藏结局" not in draft["title"] + draft["description"]
    assert "隐藏结局" not in draft["tags"] and "解锁宝箱" in draft["tags"]
    assert "00:00 第1步 解锁宝箱" in draft["description"]
    with pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1400, "height": 980})
            page.goto(base + "/studio?" + urlencode({"project": PROJECT, "job": output}))
            reply_path = f"**/api/creation/jobs/{output}/publication"
            with page.expect_response(reply_path):
                page.get_by_role("button", name="去发布：写标题和封面").click()
            pw.expect(page.get_by_label("发布预览", exact=True)).to_have_attribute(
                "src", draft["videoUrl"]
            )
            pw.expect(page.locator(".publication-title")).to_have_value(draft["title"])
            voiced = _local_narration_draft(browser, pw, base, edited, plan_id)
            assert "隐藏结局" not in voiced["text"]
            assert voiced["lines"][0] == {
                "clipId": first["clipId"],
                "outputStartFrame": 0,
                "text": "第1步，解锁宝箱",
            }
            assert "第2步，开门" in voiced["text"]
        finally:
            browser.close()
    assert {path: hash_file(path) for path in protected} == preserved


@pytest.mark.browser
@pytest.mark.parametrize(
    "movies,proven", [(True, "解锁宝箱"), (True, "额外玩法")], indirect=["movies"]
)
def test_showcase_drafts_keep_proven_topic_but_not_same_shot_contradiction(movies, proven):
    pw = pytest.importorskip("playwright.sync_api")
    base, jobs, make = movies
    render, scope = make("feature_showcase", ["隐藏结局", proven])
    parent, plan = scope["parentJobId"], scope["planId"]
    protected = [
        jobs.directory(parent) / "result/plans.json",
        jobs.directory(render) / "result/video.mp4",
    ]
    before = [hash_file(path) for path in protected]
    with pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            narration = _local_narration_draft(browser, pw, base, parent, plan)
        finally:
            browser.close()
    publication = mixed.http_json(base, f"/api/creation/jobs/{render}/publication")
    assert proven in publication["tags"]
    assert proven in narration["text"]
    assert "隐藏结局" not in publication["title"] and "隐藏结局" not in publication["tags"]
    assert "隐藏结局" not in narration["text"]
    assert [hash_file(path) for path in protected] == before
