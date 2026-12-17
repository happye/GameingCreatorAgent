"""Studio Edit workspace against the real HTTP server and job system (planner/renderer faked).

Protects the user flow, not the DOM: brief → plans → choose → export → downloadable video,
plus the draft surviving a reload.
"""

import json
import re
import threading
from urllib.parse import urlencode
from uuid import uuid4

import pytest
from test_clip_replacement_jobs import framed_replacements, replacements  # noqa: F401
from test_creation_jobs import service  # noqa: F401
from test_creation_revision_jobs import revisions  # noqa: F401
from test_narration_jobs import engine, narrated  # noqa: F401
from test_studio_narration_tools_browser import import_txt_draft

from gamingcreator.ui.server import create_server


def test_local_brief_distinguishes_shot_time_and_rejected_platform(service, monkeypatch):  # noqa: F811
    from test_inspection_http import workspace

    playwright = pytest.importorskip("playwright.sync_api")
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with workspace(service.repository) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(base + "/studio")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            sentence = page.get_by_label("一句话需求", exact=True)
            duration = page.get_by_label("秒数", exact=True)
            platform = page.locator('#studio-brief-fields select[name="platforms"]')
            parse = page.get_by_role("button", name="解析", exact=True)
            fill = page.get_by_role("button", name="填入需求", exact=True)
            expect = playwright.expect
            duration.fill("45")
            sentence.fill("开头5秒要有Boss战，不发B站")
            parse.click()
            expect(page.get_by_role("alert")).to_contain_text("明确不发")
            expect(fill).to_be_disabled()
            platform.select_option("kuaishou")
            fill.click()
            expect(duration).to_have_value("45")
            sentence.fill("剪一分钟的高光，最后十秒不要加载画面，抖音和快手都不发，只发 B 站")
            parse.click()
            expect(page.get_by_role("status", name="一句话需求状态")).to_contain_text("时长：60 秒")
            expect(duration).to_have_value("45")
            fill.click()
            expect(duration).to_have_value("60")
            expect(platform).to_have_value("bilibili")
            page.reload()
            page.get_by_role("tab", name="剪辑", exact=True).click()
            expect(duration).to_have_value("60")
            expect(platform).to_have_value("bilibili")
            sentence.fill("按稿子来做一个1:30的视频，发抖音，不要B站和快手")
            parse.click()
            status = page.get_by_role("status", name="一句话需求状态")
            expect(status).to_contain_text("时长：90 秒")
            expect(status).to_contain_text("平台：抖音")
            expect(duration).to_have_value("60")
            fill.click()
            page.reload()
            page.get_by_role("tab", name="剪辑", exact=True).click()
            expect(duration).to_have_value("90")
            expect(platform).to_have_value("douyin")
            sentence.fill("从1分30开始，抖音不要")
            parse.click()
            expect(page.get_by_role("alert")).to_contain_text("明确不发")
            expect(fill).to_be_disabled()
            expect(duration).to_have_value("90")
        finally:
            browser.close()


def test_proposal_comparison_only_lists_real_changes(service):  # noqa: F811
    from test_inspection_http import workspace

    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(service.repository) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(base + "/studio")
            page.evaluate("""async () => {
                const {h, render} = await import('/assets/vendor/preact.module.js');
                const {ProposalComparison} = await import('/assets/studio/proposal.js');
                const host = document.createElement("div");
                host.id = 'comparison-test';
                document.body.prepend(host);
                const row = {runId:'run', startUs:0, endUs:1000000, scriptDraft:'镜头'};
                const entry = (id, fps, frames) => ({
                    jobId:id, fps, plan:{id:'same', title:id, segments:[{...row, outputFrames:frames}]}
                });
                window.compare = (fps, frames) => render(h(ProposalComparison, {
                    entries:[entry('A', 30), entry('B', fps, frames)],
                    sourceName:() => '同一片源'
                }), host);
                window.compare(30, 30);
            }""")
            compare = page.locator("#comparison-test")
            compare.locator("summary").click()
            expect = playwright.expect
            expect(compare).to_contain_text("文案相同")
            expect(compare.locator(".hint")).to_have_count(0)
            expect(compare.locator("button")).to_have_count(0)
            page.evaluate("compare(30, 60)")
            expect(compare.locator(".hint")).to_have_count(2)
            expect(compare).to_contain_text("成片 2.00 秒（60 帧 · 30 fps）")
            page.evaluate("compare(60, 60)")
            expect(compare).to_contain_text("成片 1.00 秒（60 帧 · 60 fps）")
            expect(compare).to_contain_text("成片 1.00 秒（30 帧 · 30 fps）")
            expect(compare).to_contain_text("共 1 个位置不同")
        finally:
            browser.close()


def test_saved_and_legacy_gap_topics_preserve_parentheses(service):  # noqa: F811
    from test_inspection_http import workspace

    playwright = pytest.importorskip("playwright.sync_api")
    with workspace(service.repository) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.goto(base + "/studio")
            topics = page.evaluate("""async () => {
                const {gapTopics} = await import('/assets/studio/edit.js');
                const title = '转场（含对白）';
                const exact = '镜头（请预览核对或补充镜头）';
                return gapTopics({
                    topicCoverage: [
                        {topic:title, status:'missing'},
                        {topic:'主城：复活（夜）', status:'available'},
                        {topic:'命中', status:'source-matched'},
                    ],
                    gaps:['缺少主题映射：' + title + '（请预览核对或补充镜头）'],
                    advisories:['主题缺少已保存文字证据：' + exact,
                        '主题未在画面摘要中找到：旧主题（说明）（可在旁白或字幕里讲，或补充画面）',
                        '时长不足：10秒'],
                }, [title, exact]);
            }""")
            assert topics == [
                "转场（含对白）",
                "主城：复活（夜）",
                "镜头（请预览核对或补充镜头）",
                "旧主题（说明）",
            ]
        finally:
            browser.close()


def test_brief_to_exported_video(service, monkeypatch):  # noqa: F811
    playwright = pytest.importorskip("playwright.sync_api")
    import gamingcreator.ui.creation_jobs as implementation
    import gamingcreator.ui.server as server_module
    from gamingcreator.application.material_scoring import scoring_legend
    from gamingcreator.infrastructure.creation_files import write_creation

    async def runs(project):
        return {
            "runs": [
                {
                    "id": "run",
                    "status": "completed",
                    "sourceName": "测试录像",
                    "completedEligible": True,
                    "durationUs": 9_000_000,
                }
            ]
        }

    async def planner(
        project,
        runs_,
        brief,
        output,
        events,
        fps,
        selection,
        preferences=None,
        edit_kinds=None,
        *,
        repository=None,
        template=None,
    ):
        segment = {
            "runId": "run",
            "eventId": "e",
            "outputFrames": 60,
            "evidenceIds": [],
            "scriptDraft": "测试镜头",
            "sourcePath": "private",
            "score": {
                "total": 0.0,
                "coverage": 0.15,
                "parts": {"visualQuality": 0},
                "visualRange": {"startUs": 0, "endUs": 6_000_000},
                "visualSamples": [{"lumaSpread": 0}],
            },
        }
        plans = [
            {
                "id": "showcase",
                "structure": "推荐模板",
                "mode": "feature_showcase",
                "ready": True,
                "gaps": [],
                "advisories": [
                    "主题未在画面摘要中找到：转场（含对白）（可在旁白或字幕里讲，或补充画面）",
                    "主题缺少已保存文字证据：转场（含对白）",
                ],
                "scriptStatus": "draft",
                "segments": [
                    {**segment, "startUs": 0, "endUs": 2_000_000},
                    {**segment, "startUs": 4_000_000, "endUs": 6_000_000},
                ],
            },
            {
                "id": "reverse",
                "structure": "倒序",
                "ready": False,
                "gaps": ["主题缺少已保存文字证据：Boss战"],
                "scriptStatus": "draft",
                "segments": [{**segment, "startUs": 0, "endUs": 2_000_000}],
            },
        ]
        if template == "hook-first":
            plans = [
                {
                    "id": "hook-first",
                    "structure": "高分开场预案",
                    "ready": True,
                    "gaps": [],
                    "scriptStatus": "draft",
                    "segments": [
                        {
                            **segment,
                            "startUs": start,
                            "endUs": start + 1_000_000,
                            "scriptDraft": f"高分镜头 {number}",
                        }
                        for number, start in enumerate(range(500_000, 7_000_000, 2_000_000), 1)
                    ],
                }
            ]
        write_creation(
            output,
            {
                "plans.json": {
                    "schemaVersion": "creation-plan-v1",
                    "fps": fps,
                    "brief": json.loads(brief.read_text()),
                    "plans": plans[:1] if template else plans,
                    "planner": "offline-template-v1",
                    "scoring": scoring_legend(visual_measured=True),
                    **({"selectedTemplate": template} if template else {}),
                }
            },
            (),
        )

    monkeypatch.setattr(server_module, "project_runs_payload", runs)
    monkeypatch.setattr(implementation, "execute_plan_creation", planner)
    server = create_server("127.0.0.1", 0, service.repository)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with playwright.sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(base + "/studio")
            # Render wait estimate: median seconds-per-output-second of recent renders.
            rates = page.evaluate(
                """async () => {
                    const {renderRate} = await import("/assets/studio/edit.js");
                    const job = (start, end, length, kind = "render") => ({kind, status: "completed",
                        createdAt: start, updatedAt: end, video: {durationSeconds: length}});
                    const t = (s) => new Date(Date.UTC(2026, 0, 1, 0, 0, s)).toISOString();
                    return [
                        renderRate([]),
                        renderRate([job(t(0), t(20), 10), job(t(0), t(30), 10), job(t(0), t(900), 10),
                            job(t(0), t(10), 10), job(t(0), "bad", 10), job(t(0), t(50), 10, "plan")]),
                    ];
                }"""
            )
            assert rates == [None, 2]
            page.get_by_role("tab", name="剪辑").click()
            # P019: one sentence fills only the fields it states, after an explicit click.
            sentence = page.get_by_label("一句话需求", exact=True)
            original = "给新玩家做《句子游戏》30秒高光，发抖音"
            sentence.fill(original)
            page.get_by_role("button", name="解析", exact=True).click()
            parsed = page.get_by_role("status", name="一句话需求状态")
            playwright.expect(parsed).to_contain_text("时长：30 秒")
            sentence.fill(original.replace("30秒", "45秒"))
            playwright.expect(parsed).to_contain_text("时长：30 秒")
            fill_brief = page.get_by_role("button", name="填入需求")
            playwright.expect(fill_brief).to_be_disabled()
            sentence.fill(original)
            fill_brief.click()
            playwright.expect(page.locator(".brief input.input").first).to_have_value("句子游戏")
            playwright.expect(page.get_by_label("秒数")).to_have_value("30")
            playwright.expect(page.locator(".brief select").first).to_have_value("highlight")
            page.locator(".brief .runs input[type=checkbox]").check()
            page.locator(".brief input.input").first.fill("测试游戏")
            preview = page.get_by_role("button", name="预览剪辑方案")
            with page.expect_response(
                lambda r: r.request.method == "POST" and r.url.endswith("/api/creation/plans")
            ) as first:
                preview.click()
            first_plan_job_id = first.value.json()["jobId"]
            proposal = page.get_by_label("待选方案", exact=True)
            playwright.expect(proposal).to_contain_text("测试录像")
            advice = proposal.locator(".proposal-advice")
            advice.locator("summary").click()
            playwright.expect(advice).to_contain_text("转场（含对白）")
            playwright.expect(advice.locator("button")).to_have_count(0)
            advice.locator("summary").click()
            score = proposal.locator(".candidate-score").first
            score.locator("summary").click()
            playwright.expect(score).to_contain_text("画面亮度对比分 0.00")
            playwright.expect(score).to_contain_text("原片 0.00–6.00 秒，不代表清晰度")
            playwright.expect(score).to_contain_text("取帧亮度对比：0.000 · 权重 15%")
            playwright.expect(score).to_contain_text("情绪强度：未知")
            score.locator("summary").click()
            central = page.get_by_role("region", name="预览窗")
            raw = central.get_by_label("候选片段预览").locator("video")
            proposal.get_by_role("button", name="看片段", exact=True).first.click()
            playwright.expect(raw).to_have_count(1)
            playwright.expect(raw.first).to_be_visible()
            proposal.get_by_role("button", name="加入预览", exact=True).first.click()
            playwright.expect(raw).to_have_count(2)
            playwright.expect(raw.nth(1)).to_be_visible()
            central.get_by_role("button", name="关闭预览").first.click()
            playwright.expect(raw).to_have_count(1)
            playwright.expect(page.locator(".timeline .clip")).to_have_count(0)
            playwright.expect(
                page.get_by_role("button", name="导出成片", exact=True)
            ).to_be_disabled()
            page.get_by_label("剪辑结构", exact=True).select_option("hook-first")
            preview.click()
            playwright.expect(proposal).to_have_attribute("data-plan-id", "hook-first")
            playwright.expect(raw).to_have_count(0)
            proposal.get_by_role("button", name="看片段", exact=True).first.click()
            for count in range(2, 5):
                proposal.get_by_role("button", name="加入预览", exact=True).first.click()
                playwright.expect(raw).to_have_count(count)
            playwright.expect(proposal.get_by_role("button", name="加入预览")).to_have_count(0)
            panes = central.get_by_label("原片预览", exact=True)
            playwright.expect(panes.first).to_contain_text("0.50–1.50")
            playwright.expect(panes.nth(3)).to_contain_text("6.50–7.50")
            pane_video = raw.nth(3).element_handle()
            panes.nth(3).locator(".proposal-pane-grip").drag_to(panes.first.locator("strong"))
            playwright.expect(panes.first).to_contain_text("6.50–7.50")
            assert raw.first.evaluate("(v, previous) => v === previous", pane_video)
            central.get_by_role("button", name="将预览窗前移", exact=True).first.click()
            playwright.expect(panes.first).to_contain_text("0.50–1.50")
            compare = page.locator("details").filter(has_text="对照两个方案")
            compare.get_by_text("对照两个方案", exact=True).click()
            playwright.expect(compare).to_contain_text("4 个位置不同，显示最早的 2 个差异")
            playwright.expect(compare.locator(".pair .hint")).to_have_count(4)
            playwright.expect(compare).to_contain_text("高分镜头 1")
            playwright.expect(compare).to_contain_text("测试录像 0.00–2.00 秒")
            playwright.expect(compare).not_to_contain_text("高分镜头 3")
            playwright.expect(compare).to_contain_text("成片 2.00 秒（60 帧 · 30 fps）")
            comparison_posts = []
            page.on(
                "request",
                lambda r: comparison_posts.append(r.url) if r.method == "POST" else None,
            )
            expand = compare.get_by_role("button", name="展开全部 4 个差异")
            expand.click()
            playwright.expect(compare.locator(".pair .hint")).to_have_count(8)
            playwright.expect(compare).to_contain_text("高分镜头 4")
            playwright.expect(compare).to_contain_text("第 4 段 无")
            compare.get_by_role("button", name="收起差异").click()
            playwright.expect(compare.locator(".pair .hint")).to_have_count(4)
            expand.click()
            compare.get_by_role("button", name="查看这套方案").click()
            playwright.expect(compare.locator(".pair .hint")).to_have_count(4)
            assert not comparison_posts
            playwright.expect(proposal).to_have_attribute("data-plan-id", "showcase")
            playwright.expect(page.locator(".plan")).to_have_count(0)
            playwright.expect(page.locator(".timeline .clip")).to_have_count(0)
            playwright.expect(
                page.get_by_role("button", name="导出成片", exact=True)
            ).to_be_disabled()
            proposal.get_by_role("button", name="选用并打开剪辑").click()
            playwright.expect(page.locator(".plan")).to_have_count(1)
            playwright.expect(page.locator(".plan").first).to_have_attribute("aria-current", "true")
            playwright.expect(page.locator(".timeline .clip")).to_have_count(2)
            # Subtitle style is offered only for burned subtitles and travels with the export.
            page.get_by_role("tab", name="导出").click()
            style = page.locator("select:has(option[value=boxed])")
            playwright.expect(style).to_have_count(0)
            page.locator("select:has(option[value=burn])").select_option("burn")
            style.select_option("boxed")
            with page.expect_request(
                lambda r: r.method == "POST" and r.url.endswith("/api/creation/renders")
            ) as submitted:
                page.get_by_role("button", name="导出成片").click()
            body = json.loads(submitted.value.post_data)
            assert body["planJobId"] == first_plan_job_id and body["planId"] == "showcase"
            assert body["subtitleMode"] == "burn" and body["subtitleStyle"] == "boxed"
            playwright.expect(page.locator("a[download]")).to_have_attribute(
                "href", re.compile(r"^/api/creation/jobs/[0-9a-f]{32}/video\?download=1$")
            )
            # J1 fourth trial: a bare `download` attribute became download="true" in htm,
            # so the browser saved the file as "true". The real click must save an MP4.
            with page.expect_download() as pending:
                page.locator("a[download]").click()
            assert pending.value.suggested_filename.endswith(".mp4")
            assert page.locator("a[download]").get_attribute("download").endswith(".mp4")
            assert pending.value.failure() is None
            # The page never scrolls; panels do.
            assert page.evaluate("document.documentElement.scrollHeight <= innerHeight")
            # A render still running when the page reloads stays visible and blocks re-export.
            running_id = re.search(
                r"jobs/([0-9a-f]{32})/video", page.locator("a[download]").get_attribute("href")
            ).group(1)

            def still_running(route):
                body = route.fetch().json()
                body.update(status="running")
                body.pop("artifact", None)
                route.fulfill(json=body)

            page.route(f"**/api/creation/jobs/{running_id}", still_running)
            page.reload()
            playwright.expect(page.get_by_text("正在生成成片（已用")).to_be_visible()
            playwright.expect(page.get_by_role("button", name="正在生成…")).to_be_disabled()
            page.unroute(f"**/api/creation/jobs/{running_id}")
            playwright.expect(page.locator("a[download]")).to_be_visible()
            # The brief survives a reload, and the last result reopens.
            page.reload()
            playwright.expect(page.locator(".brief input.input").first).to_have_value("测试游戏")
            playwright.expect(page.locator("a[download]")).to_be_visible()
            # Reopening a video brings back its plans, and export stays on screen.
            playwright.expect(page.locator(".plan")).to_have_count(1)
            export = page.get_by_role("button", name="导出成片")
            playwright.expect(export).to_be_enabled()
            assert export.evaluate("e => e.getBoundingClientRect().bottom <= innerHeight")
            # Both routes from Edit must open the displayed render.
            render_id = re.search(
                r"jobs/([0-9a-f]{32})/video", page.locator("a[download]").get_attribute("href")
            ).group(1)
            with page.expect_request(lambda r: f"/jobs/{render_id}/publication" in r.url):
                page.get_by_role("tab", name="发布", exact=True).click()
            page.get_by_role("tab", name="剪辑", exact=True).click()
            with page.expect_request(lambda r: f"/jobs/{render_id}/publication" in r.url):
                page.get_by_role("button", name="去发布：写标题和封面").click()
            playwright.expect(page.get_by_role("tab", name="发布")).to_have_attribute(
                "aria-selected", "true"
            )
            page.get_by_role("tab", name="剪辑").click()
            # A previous detail check must not hide the incoming topic search.
            page.get_by_role("tab", name="素材", exact=True).click()
            page.get_by_label("搜索方式", exact=True).select_option("detail")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            # P024: a missing topic offers a one-click search in the Assets workspace.
            gap = page.get_by_role("button", name="在素材里找「转场（含对白）」", exact=True)
            playwright.expect(gap).to_have_count(1)
            origin_plan = gap.locator("xpath=ancestor::article[1]").get_attribute("data-plan-id")
            gap.click()
            playwright.expect(page.get_by_role("tab", name="素材")).to_have_attribute(
                "aria-selected", "true"
            )
            playwright.expect(page.get_by_label("搜索方式", exact=True)).to_have_value("literal")
            playwright.expect(page.get_by_label("搜索片段")).to_have_value("转场（含对白）")
            playwright.expect(page.get_by_label("搜索范围")).to_have_value("plan")
            # Work lists use Chinese states and mark the newest finished item.
            playwright.expect(
                page.locator(".row .meta", has_text="最新 · 打开").first
            ).to_be_visible()
            # Finished renders show their frame size so attempts can be told apart.
            playwright.expect(page.locator(".video-facts").first).to_contain_text("横屏 1280×720")
            page.get_by_role("button", name="返回原方案", exact=True).click()
            playwright.expect(page.get_by_role("tab", name="剪辑", exact=True)).to_have_attribute(
                "aria-selected", "true"
            )
            playwright.expect(page.locator(".plan")).to_have_count(1)
            playwright.expect(
                page.locator(f'[data-plan-id="{origin_plan}"] .plan')
            ).to_have_attribute("aria-current", "true")

            # Saved multi-plan jobs can have an inactive, unready plan with a gap.
            legacy_request = first.value.request.post_data_json
            legacy_request.pop("template")
            legacy_request["requestId"] = uuid4().hex
            legacy = page.request.post(
                base + "/api/creation/plans", data=legacy_request, headers={"Origin": base}
            )
            assert legacy.ok, legacy.text()
            legacy_id = legacy.json()["jobId"]
            page.wait_for_function(
                """async id => (await (await fetch('/api/creation/jobs/' + id)).json())
                    .status === 'completed'""",
                arg=legacy_id,
            )
            query = urlencode({"project": legacy_request["projectId"], "job": legacy_id})
            page.goto(base + "/studio?" + query)
            available = page.locator('[data-plan-id="showcase"] .plan')
            missing = page.locator('[data-plan-id="reverse"]')
            playwright.expect(available).to_have_attribute("aria-current", "true")
            missing.get_by_role("button", name="在素材里找「Boss战」").click()
            page.get_by_role("button", name="返回原方案", exact=True).click()
            playwright.expect(missing.locator(".plan")).to_have_attribute("aria-current", "true")
            playwright.expect(
                page.get_by_text("方案还没有可编辑的镜头", exact=False)
            ).to_be_visible()
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_edit_clip_save_version_and_command(revisions, monkeypatch):  # noqa: F811
    """Clip edits save as a version that reopens after a reload; commands preview first."""
    playwright = pytest.importorskip("playwright.sync_api")
    import gamingcreator.ui.server as server_module

    jobs, root, _ = revisions

    async def runs(project):
        return {
            "runs": [
                {
                    "id": "run",
                    "status": "completed",
                    "sourceName": "录像",
                    "completedEligible": True,
                }
            ]
        }

    monkeypatch.setattr(server_module, "project_runs_payload", runs)
    server = create_server("127.0.0.1", 0, jobs.repository)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    prefs = json.dumps({"project": "artifacts/project", "workspace": "edit"})
    last = json.dumps({"artifacts/project": {"id": root, "kind": "plan"}})
    try:
        with playwright.sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.add_init_script(
                f"if (!sessionStorage.seeded) {{ sessionStorage.seeded = 1;"
                f" localStorage.setItem('studio-v1', {prefs!r}); localStorage.setItem('studio-last-job-v1', {last!r}); }}"
            )
            page.goto(base + "/studio")
            clips = page.locator(".timeline .clip")
            playwright.expect(page.get_by_text("方案原样")).to_be_visible()
            playwright.expect(page.get_by_label("版本保存状态")).to_have_text(
                "修改镜头、声音或叠加后可保存新版本"
            )
            playwright.expect(
                page.get_by_role("button", name="保存版本", exact=True)
            ).to_be_disabled()
            # Step undo/redo: Delete a shot, Ctrl+Z brings it back clean, Ctrl+Shift+Z redoes.
            count = clips.count()
            clips.nth(1).click()
            # Delete acts on the selection; wait until the click has selected the clip.
            playwright.expect(clips.nth(1)).to_have_attribute("aria-current", "true")
            # An in-flight export references a frozen saved version. Keep the
            # selection but do not let keyboard shortcuts mutate its timeline.
            pending = []
            page.route("**/api/creation/renders", lambda route: pending.append(route), times=1)
            export = page.locator(".export-movie")
            with page.expect_request("**/api/creation/renders"):
                export.click()
            playwright.expect(export).to_be_disabled()
            try:
                for key in ("Delete", "Backspace"):
                    page.keyboard.press(key)
                    playwright.expect(clips).to_have_count(count)
                    playwright.expect(clips.nth(1)).to_have_attribute("aria-current", "true")
                    playwright.expect(page.get_by_text("方案原样")).to_be_visible()
            finally:
                pending.pop().fulfill(status=409, json={"message": "测试：导出未提交"})
            playwright.expect(export).to_be_enabled()
            page.keyboard.press("Delete")
            playwright.expect(clips).to_have_count(count - 1)
            page.keyboard.press("Control+z")
            playwright.expect(clips).to_have_count(count)
            playwright.expect(page.get_by_text("方案原样")).to_be_visible()
            page.keyboard.press("Control+Shift+z")
            playwright.expect(clips).to_have_count(count - 1)
            page.get_by_role("button", name="撤销一步").click()
            playwright.expect(clips).to_have_count(count)
            playwright.expect(page.get_by_role("button", name="撤销一步")).to_be_disabled()
            playwright.expect(page.get_by_role("button", name="重做")).to_be_enabled()
            # J1 2026-11-11: drag the selected shot's edge to trim it; one drag = one undo step.
            clips.nth(1).click()
            out_point = page.get_by_label("出点", exact=True)
            before_text = out_point.input_value()
            before = float(before_text)
            handle = page.get_by_label("拖动裁剪出点").bounding_box()
            x, y = handle["x"] + handle["width"] / 2, handle["y"] + handle["height"] / 2
            page.mouse.move(x, y)
            page.mouse.down()
            page.mouse.move(x - 30, y, steps=3)
            page.mouse.move(x - 60, y, steps=3)
            page.mouse.up()
            playwright.expect(out_point).not_to_have_value(before_text)
            assert 3.0 < float(out_point.input_value()) < before
            page.get_by_role("button", name="撤销一步").click()
            playwright.expect(out_point).to_have_value(before_text)
            # Stage C: click the volume line to add a keyframe, drag it down; each is one step.
            line = page.get_by_label("原声增益线")
            box = line.bounding_box()
            page.mouse.click(box["x"] + box["width"] / 2, box["y"] + 4)
            point = line.get_by_role("slider")
            playwright.expect(point).to_have_count(1)
            assert point.get_attribute("aria-valuenow") == "0"
            dot = point.bounding_box()
            cx, cy = dot["x"] + dot["width"] / 2, dot["y"] + dot["height"] / 2
            page.mouse.move(cx, cy)
            page.mouse.down()
            page.mouse.move(cx, cy + 8, steps=3)
            page.mouse.move(cx, cy + 14, steps=3)
            page.mouse.up()
            playwright.expect(point).to_have_count(1)  # releasing the drag adds nothing
            assert float(point.get_attribute("aria-valuenow")) < -10
            page.get_by_role("button", name="撤销一步").click()
            playwright.expect(point).to_have_attribute("aria-valuenow", "0")
            page.get_by_role("button", name="撤销一步").click()
            playwright.expect(point).to_have_count(0)
            page.get_by_role("tab", name="导出", exact=True).click()
            for label, suffix in [
                ("下载 FCPXML", ".fcpxml"),
                ("下载 OTIO", ".otio"),
                ("下载 Premiere XML", "-premiere.xml"),
            ]:
                with page.expect_download() as pending:
                    page.get_by_role("button", name=label, exact=True).click()
                download = pending.value
                assert download.suggested_filename.endswith(suffix)
                assert download.failure() is None
            page.route(
                "**/timeline?**",
                lambda route: route.fulfill(
                    status=403,
                    content_type="application/json",
                    body='{"error":{"message":"套餐不允许时间线导出"}}',
                ),
            )
            page.get_by_role("button", name="下载 Premiere XML", exact=True).click()
            playwright.expect(page.get_by_label("时间线下载状态")).to_have_text(
                "套餐不允许时间线导出"
            )
            page.unroute("**/timeline?**")
            pending_routes, downloads = [], []
            page.on("download", lambda download: downloads.append(download))
            page.route("**/timeline?**", lambda route: pending_routes.append(route))
            page.get_by_role("button", name="下载 Premiere XML", exact=True).click()
            page.wait_for_timeout(100)
            assert pending_routes
            page.get_by_role("tab", name="镜头", exact=True).click()

            clips.nth(1).click()
            page.get_by_label("速度").select_option("2/1")
            playwright.expect(page.locator(".clip-speed")).to_have_text("2×")
            # Changing the draft while a response waits must never download an old base.
            pending_routes[0].fulfill(status=200, content_type="application/xml", body="<xmeml/>")
            page.wait_for_timeout(100)
            assert not downloads
            page.unroute("**/timeline?**")
            page.get_by_role("tab", name="导出", exact=True).click()
            playwright.expect(
                page.get_by_role("button", name="下载 Premiere XML", exact=True)
            ).to_be_disabled()
            playwright.expect(page.get_by_label("时间线下载状态")).to_have_text("请先保存版本")
            # With a clip selected, sound and export stay one tab away.
            page.get_by_role("tab", name="声音").click()
            playwright.expect(page.get_by_role("button", name="导入旁白稿")).to_be_visible()
            page.get_by_role("tab", name="镜头").click()
            playwright.expect(page.get_by_label("当前作品")).to_have_value("")
            playwright.expect(page.get_by_label("镜头快照状态")).to_contain_text("最近编辑快照")
            page.reload()
            page.get_by_role("button", name="恢复镜头快照", exact=True).click()
            playwright.expect(page.locator(".clip-speed")).to_have_text("2×")
            page.get_by_role("button", name="保存版本", exact=True).click()
            playwright.expect(page.get_by_text("已保存的版本")).to_be_visible()
            page.reload()
            playwright.expect(page.get_by_text("已保存的版本")).to_be_visible()
            playwright.expect(page.locator(".clip-speed")).to_have_text("2×")
            # A one-line command previews first; only the clip it changes is highlighted.
            page.get_by_label("一句话修改镜头").fill("第1个镜头慢放")
            page.get_by_role("button", name="预览改动").click()
            playwright.expect(page.locator(".timeline .clip.changed")).to_have_count(1)
            playwright.expect(page.get_by_label("版本保存状态")).to_have_text(
                "请先应用或取消创作助手的改动"
            )
            playwright.expect(
                page.get_by_role("button", name="保存版本", exact=True)
            ).to_be_disabled()
            # Export says why it is unavailable, visibly, not only in a tooltip.
            playwright.expect(page.get_by_role("status", name="导出状态")).to_have_text(
                "先应用或取消一句话修改"
            )
            playwright.expect(
                page.get_by_role("button", name="导出成片", exact=True)
            ).to_be_disabled()
            page.get_by_role("button", name="应用").click()
            playwright.expect(page.get_by_role("status", name="导出状态")).to_have_count(0)
            playwright.expect(page.get_by_text("有未保存的修改")).to_be_visible()
            # Ordinary tabs retain dirty edits. Hidden editors cannot handle Delete.
            dialogs = []
            current_clips = page.locator('[data-workspace="edit"] .timeline .clip')
            clip_count = current_clips.count()
            current_clips.first.click()
            page.on("dialog", lambda d: (dialogs.append(d.message), d.dismiss()))
            page.get_by_role("tab", name="素材").click()
            playwright.expect(page.get_by_role("tab", name="素材")).to_have_attribute(
                "aria-selected", "true"
            )
            page.keyboard.press("Delete")
            page.get_by_role("tab", name="剪辑").click()
            playwright.expect(page.get_by_text("有未保存的修改")).to_be_visible()
            playwright.expect(current_clips).to_have_count(clip_count)
            page.get_by_role("tab", name="发布").click()
            page.get_by_role("tab", name="剪辑").click()
            playwright.expect(page.get_by_text("有未保存的修改")).to_be_visible()
            assert not dialogs
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_narration_draft_synthesize_and_save(narrated, monkeypatch):  # noqa: F811
    """Narration: draft → edit → local voice → placed in the version and back after a reload."""
    playwright = pytest.importorskip("playwright.sync_api")
    import gamingcreator.ui.server as server_module

    async def runs(project):
        return {
            "runs": [
                {
                    "id": "run",
                    "status": "completed",
                    "sourceName": "录像",
                    "completedEligible": True,
                }
            ]
        }

    monkeypatch.setattr(server_module, "project_runs_payload", runs)
    server = create_server("127.0.0.1", 0, narrated.jobs.repository)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    prefs = json.dumps({"project": "artifacts/project", "workspace": "edit"})
    last = json.dumps({"artifacts/project": {"id": narrated.root, "kind": "plan"}})
    try:
        with playwright.sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.add_init_script(
                "if (!sessionStorage.seeded) { sessionStorage.seeded = 1;"
                f" localStorage.setItem('studio-v1', {prefs!r});"
                f" localStorage.setItem('studio-last-job-v1', {last!r}); }}"
            )
            page.goto(base + "/studio")
            # Sound is reached from the empty narration lane under the timeline.
            page.get_by_role("button", name=re.compile("旁白轨：未添加")).click()
            playwright.expect(page.get_by_role("tab", name="声音")).to_have_attribute(
                "aria-selected", "true"
            )
            import_txt_draft(page)
            page.get_by_role("textbox", name="旁白稿", exact=True).fill("测试旁白")
            page.get_by_role("button", name="合成旁白").click()
            playwright.expect(page.locator(".lane.voice")).to_contain_text("秒")
            playwright.expect(page.get_by_text("有未保存的修改")).to_be_visible()
            page.get_by_role("button", name="保存版本").click()
            playwright.expect(page.get_by_text("已保存的版本")).to_be_visible()
            page.reload()
            playwright.expect(page.locator(".lane.voice")).to_contain_text("秒")
            page.locator(".lane.voice").click()
            playwright.expect(page.get_by_role("button", name="移除旁白")).to_be_visible()
            assert narrated.engine.synthesized == 1
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize(
    ("voice", "script", "amount"),
    [
        ("cosyvoice:longanyang", "测试旁白", "0.0008"),
        ("qwen-tts:xunanchuan_v3.1", "中 文。", "0.00084"),
    ],
)
def test_cloud_voice_confirms_cost_before_paying(narrated, monkeypatch, voice, script, amount):  # noqa: F811
    """Free local voice stays default; explicitly choosing cloud requires cost confirmation."""
    playwright = pytest.importorskip("playwright.sync_api")
    import io
    import wave

    import gamingcreator.infrastructure.cosyvoice_tts as tts
    import gamingcreator.ui.server as server_module

    calls = []
    if voice.startswith("qwen-tts:"):
        narrated.engine.voices = []  # A cloud VM has no Windows voice.

    def fake(text, name, timeout=60.0, transport=None):
        calls.append(name)
        buffer = io.BytesIO()
        with wave.open(buffer, "wb") as wav:
            wav.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            wav.writeframes(bytes([16, 0]) * 2400)
        return tts.CloudSpeech(buffer.getvalue(), 8, "provider")

    async def runs(project):
        return {
            "runs": [
                {
                    "id": "run",
                    "status": "completed",
                    "sourceName": "录像",
                    "completedEligible": True,
                }
            ]
        }

    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-only")
    monkeypatch.setenv("DASHSCOPE_WORKSPACE_ID", "ws-example")
    monkeypatch.setattr(tts, "synthesize", fake)
    monkeypatch.setattr(server_module, "project_runs_payload", runs)
    server = create_server("127.0.0.1", 0, narrated.jobs.repository)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    prefs = json.dumps({"project": "artifacts/project", "workspace": "edit"})
    last = json.dumps({"artifacts/project": {"id": narrated.root, "kind": "plan"}})
    try:
        with playwright.sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.add_init_script(
                f"localStorage.setItem('studio-v1', {prefs!r});"
                f" localStorage.setItem('studio-last-job-v1', {last!r});"
            )
            page.goto(base + "/studio")
            # Sound is reached from the empty narration lane under the timeline.
            page.get_by_role("button", name=re.compile("旁白轨：未添加")).click()
            playwright.expect(page.get_by_role("tab", name="声音")).to_have_attribute(
                "aria-selected", "true"
            )
            import_txt_draft(page)
            page.get_by_role("textbox", name="旁白稿", exact=True).fill(script)
            voices = page.get_by_label("声音", exact=False).first
            playwright.expect(voices).to_have_value("v1" if narrated.engine.voices else "")
            playwright.expect(
                page.get_by_role("button", name="合成旁白", exact=True)
            ).to_be_visible()
            assert calls == []
            models = page.get_by_label("配音模型", exact=True)
            models.select_option("cosyvoice-v3-flash")
            playwright.expect(voices).to_have_value("cosyvoice:longanyang")
            if voice.startswith("qwen-tts:"):
                models.select_option("qwen-audio-3.1-tts-plus")
                playwright.expect(voices).to_have_value(voice)
                voices.select_option("qwen-tts:longanfengyue_v3.1")
                assert not calls
            voices.select_option(voice)
            pay = page.get_by_role("button", name=f"确认付费合成（约 ￥{amount}）", exact=True)
            playwright.expect(pay).to_be_visible()
            assert not calls
            pay.click()
            playwright.expect(page.locator(".lane.voice")).to_contain_text("秒")
            assert calls == [voice.split(":")[1]]
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


def test_clip_basket_search_add_and_plan_uses_only_basket(service, monkeypatch):  # noqa: F811
    """Search → add to basket (button and B key) → 用片段篮生成方案 → planner gets those events."""
    playwright = pytest.importorskip("playwright.sync_api")
    import gamingcreator.ui.creation_jobs as implementation
    import gamingcreator.ui.server as server_module
    from gamingcreator.infrastructure.creation_files import write_creation

    seen = []

    async def runs(project):
        return {
            "runs": [
                {
                    "id": "run",
                    "status": "completed",
                    "sourceName": "录像",
                    "completedEligible": True,
                    "durationUs": 6_000_000,
                    "mediaId": "m",
                    "sourceSha256": "a" * 64,
                }
            ]
        }

    async def planner(
        project,
        runs_,
        brief,
        output,
        events,
        fps,
        selection,
        preferences=None,
        edit_kinds=None,
        clip_ranges=None,
        *,
        repository=None,
        template=None,
    ):
        seen.append(list(events))
        assert clip_ranges and len(clip_ranges) == len(events)
        segment = {
            "runId": "run",
            "eventId": events[0],
            "outputFrames": 60,
            "evidenceIds": [],
            "scriptDraft": "x",
            "sourcePath": "p",
            "startUs": 0,
            "endUs": 2_000_000,
        }
        plans = [
            {
                "id": "a",
                "structure": "推荐模板",
                "mode": "feature_showcase",
                "ready": True,
                "gaps": [],
                "scriptStatus": "draft",
                "segments": [segment],
            }
        ]
        write_creation(
            output,
            {
                "plans.json": {
                    "schemaVersion": "creation-plan-v1",
                    "fps": fps,
                    "brief": json.loads(brief.read_text()),
                    "plans": plans,
                    **({"selectedTemplate": template} if template else {}),
                }
            },
            (),
        )

    facts = ["角色跳跃躲开陷阱", "角色跳跃收集金币", "菜单界面"]
    timeline = [
        {
            "eventId": f"run:m:event:{i}",
            "startUs": i * 2_000_000,
            "endUs": (i + 1) * 2_000_000,
            "startTimecode": f"00:00:0{2 * i}.000",
            "endTimecode": f"00:00:0{2 * i + 2}.000",
            "displayFacts": [fact],
            "evidenceIds": [],
            "mechanicTags": [],
        }
        for i, fact in enumerate(facts)
    ]
    inspect = {
        "runId": "run",
        "timeline": timeline,
        "evidence": [],
        "media": {
            "id": "m",
            "sha256": "a" * 64,
            "videoUrl": "/api/media?project=artifacts%2Fproject&run=run",
            "durationUs": 6_000_000,
        },
    }
    monkeypatch.setattr(server_module, "project_runs_payload", runs)
    monkeypatch.setattr(implementation, "execute_plan_creation", planner)
    server = create_server("127.0.0.1", 0, service.repository)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with playwright.sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route(
                lambda url: "/api/inspect?" in url, lambda route: route.fulfill(json=inspect)
            )
            # The initial proposal is local. AI suggestions remain an explicit second action.
            actions = []
            page.route(
                "**/api/creation/reasoning/config",
                lambda route: route.fulfill(json={"available": True}),
            )

            def reasoning(route):
                action = json.loads(route.request.post_data)["action"]
                actions.append(action)
                if action == "prepare_plan":
                    budget = {"eligible": True, "monthSpentCny": "0", "monthCapCny": "30"}
                    budget |= {"videoSpentCny": "0", "videoCapCny": "1", "ceilingCny": "0.03"}
                    quote = {"preparedHash": "a" * 64, "snapshotFingerprint": "b" * 64}
                    return route.fulfill(json={**quote, "maxCostCny": "2", "budget": budget})
                plan = {"title": "AI 新手向", "structure": "先讲跳跃", "actualFrames": 60}
                plan |= {"targetFrames": 60, "durationStatus": "target-met", "segments": []}
                preview = {"fps": 30, "plans": [plan]}
                return route.fulfill(json={"status": "completed", "planPreview": preview})

            page.route("**/api/creation/reasoning", reasoning)
            page.goto(base + "/studio")
            page.get_by_label("搜索片段").fill("跳跃")
            playwright.expect(page.locator(".clip-search .hit")).to_have_count(2)
            page.locator(".clip-search .hit").first.get_by_role("button", name="加入片段篮").click()
            # The second hit: open it on the timeline, then add it with the B key.
            page.locator(".clip-search .hit-main").nth(1).click()
            playwright.expect(page.get_by_role("button", name="加入片段篮").last).to_be_visible()
            page.locator(".viewer").click()
            page.keyboard.press("b")
            playwright.expect(page.locator(".basket .hit")).to_have_count(2)
            page.get_by_role("button", name="用片段篮生成方案").click()
            playwright.expect(page.locator(".basket-option input")).to_be_checked()
            page.locator(".brief input.input").first.fill("测试游戏")
            page.get_by_role("button", name="预览剪辑方案").click()
            page.get_by_role("button", name="选用并打开剪辑").click()
            playwright.expect(page.locator(".plan")).to_have_count(1)
            assert seen == [["run:m:event:0", "run:m:event:1"]]
            assert actions == []
            page.locator(".dynamic-planning > summary").click()
            page.get_by_role("button", name="让 AI 重新策划").click()
            playwright.expect(page.get_by_label("动态方案预览")).to_contain_text("AI 新手向")
            assert actions == ["prepare_plan", "execute_budget"]
            # The basket survives a reload.
            page.reload()
            page.get_by_role("tab", name="素材").click()
            playwright.expect(page.locator(".basket .hit")).to_have_count(2)
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.parametrize("fixture_name", ["replacements", "framed_replacements"])
def test_replace_clip_saves_and_follow_up_edit_keeps_manifest(fixture_name, request, monkeypatch):
    """Replace a clip's footage, save; then edit that version again and save once more."""
    playwright = pytest.importorskip("playwright.sync_api")
    import gamingcreator.ui.server as server_module

    jobs, root, _ = request.getfixturevalue(fixture_name)

    async def runs(project):
        listed = [
            {"id": i, "status": "completed", "sourceName": i, "completedEligible": True}
            for i in ("run", "B")
        ]
        return {"runs": listed}

    monkeypatch.setattr(server_module, "project_runs_payload", runs)
    server = create_server("127.0.0.1", 0, jobs.repository)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    prefs = json.dumps({"project": "artifacts/project", "workspace": "edit"})
    last = json.dumps({"artifacts/project": {"id": root, "kind": "plan"}})
    try:
        with playwright.sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.add_init_script(
                "if (!sessionStorage.seeded) { sessionStorage.seeded = 1;"
                f" localStorage.setItem('studio-v1', {prefs!r});"
                f" localStorage.setItem('studio-last-job-v1', {last!r}); }}"
            )
            page.goto(base + "/studio")
            playwright.expect(page.get_by_text("方案原样")).to_be_visible()
            if fixture_name == "replacements":
                # The same event ID and time span on another recording are different footage.
                changed = page.locator(".timeline .clip.changed .clip-no")
                command = page.get_by_label("一句话修改镜头")
                # Even a stationary middle shot must not be crossed by a local sort.
                page.locator("#version-protection summary").click()
                guard = page.get_by_label("保护第 2 镜", exact=True)
                guard.check()
                command.fill("第1到第3个镜头倒序")
                preview = page.get_by_role("button", name="预览改动", exact=True)
                preview.click()
                dock = page.locator(".dock.assistant")
                playwright.expect(dock).to_contain_text("重排涉及受保护镜头")
                playwright.expect(
                    dock.get_by_role("button", name="应用", exact=True)
                ).to_have_count(0)
                guard.uncheck()
                page.get_by_label("保护首镜", exact=True).check()
                command.fill("第2到第3个镜头倒序")
                preview.click()
                playwright.expect(dock).to_contain_text("将会：第2到第3个镜头倒序")
                dock.get_by_role("button", name="取消", exact=True).click()
                playwright.expect(changed).to_have_count(0)
                page.get_by_label("保护首镜", exact=True).uncheck()
                command.fill("第1个镜头换成候选1")
                preview.click()
                playwright.expect(changed).to_have_text(["1"])
                dock.get_by_role("button", name="取消", exact=True).click()
                playwright.expect(changed).to_have_count(0)
                command.fill("第1个镜头换成候选1，然后第3个镜头换成候选2。")
                preview.click()
                playwright.expect(changed).to_have_text(["1", "3"])
                dock.get_by_role("button", name="取消", exact=True).click()
                playwright.expect(changed).to_have_count(0)
                command.fill("第1个镜头换成候选1，然后第1个镜头换成候选2")
                preview.click()
                playwright.expect(dock).to_contain_text("重复替换")
                command.fill("第1个镜头换成候选1，然后把音乐放大")
                preview.click()
                playwright.expect(dock).to_contain_text("没听懂")
                playwright.expect(changed).to_have_count(0)
                command.fill("第1个镜头换成候选1，然后第2个镜头慢放")
                page.get_by_role("button", name="预览改动", exact=True).click()
                playwright.expect(changed).to_have_text(["1", "2"])
                page.locator(".dock.assistant").get_by_role(
                    "button", name="取消", exact=True
                ).click()
                playwright.expect(changed).to_have_count(0)
                command.fill("删掉第1个镜头")
                page.get_by_role("button", name="预览改动", exact=True).click()
                playwright.expect(page.locator(".timeline .clip")).to_have_count(2)
                playwright.expect(changed).to_have_count(0)
                page.locator(".dock.assistant").get_by_role(
                    "button", name="取消", exact=True
                ).click()
                playwright.expect(page.locator(".timeline .clip")).to_have_count(3)
            # The plan uses one recording; the other's clips are free to swap in.
            page.locator(".timeline .clip").first.click()
            score = page.get_by_label("镜头编辑", exact=True).locator(".candidate-score")
            score.locator("summary").click(timeout=5000)
            playwright.expect(score.locator("li")).to_have_count(8)
            playwright.expect(score).to_contain_text("已测维度占权重 40%")
            playwright.expect(score).to_contain_text("取帧亮度对比：未知")
            playwright.expect(score).to_contain_text("候选可用时长：1.000 · 权重 10%")
            page.get_by_role("button", name="替换这段画面").click()
            choices = page.get_by_role("button", name="换成这段")
            playwright.expect(choices.first).to_be_visible()
            choices.first.click()
            playwright.expect(score).to_have_count(0)
            page.get_by_role("button", name="保存版本", exact=True).click()
            playwright.expect(page.get_by_text("已保存的版本")).to_be_visible()
            page.reload()
            playwright.expect(page.get_by_text("已保存的版本")).to_be_visible()
            page.locator(".timeline .clip").first.click()
            playwright.expect(score).to_have_count(0)
            page.locator(".timeline .clip").last.click()
            page.get_by_label("速度").select_option("2/1")
            page.get_by_role("button", name="保存版本", exact=True).click()
            playwright.expect(page.get_by_text("已保存为新版本。")).to_be_visible()
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
