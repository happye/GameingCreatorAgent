"""A locked script uses local narration timing to find and confirm footage."""

import re
from urllib.parse import parse_qs, urlsplit

import pytest
from test_inspection_http import workspace
from test_studio_crosscut_browser import MANUAL_PLAN, PROJECT, playwright
from test_studio_crosscut_browser import crosscut_media as crosscut_media

pytestmark = pytest.mark.browser

SCRIPT_TEXT = "攻击。\n采集。"
DAMAGE_LINE = "总伤害为８，４２５。"
LONG_LINES = ("火箭发射。", "驾驶舱里有人。", "采集花朵。", "出海钓鱼。", "驾驶舱附近出现角色。")
ACTION = "离开驾驶舱，又能在舰船和空间站里探索，或下地徒步作战。"
ACTION_SCRIPT = "攻击。\n" + ACTION
NARRATIONS = "/api/creation/narrations"
VOICES = "/api/creation/voices"
ASSET_JOB = "c" * 32
RECEIPT = "d" * 64
JOB_PATH = f"/api/creation/jobs/{ASSET_JOB}"
TIMING_PATH = f"{JOB_PATH}/narration-timing"
VOICE = {"voiceId": "v1", "description": "本机中文", "language": "804", "paid": False}
SAVE_ERROR = "测试模拟首版保存失败"


@pytest.fixture
def script_first(crosscut_media, request):
    root, runs, views, image = crosscut_media
    scenario = getattr(request, "param", "")
    prepared = scenario == "prepared"
    action = scenario in {"action-gap", "action-observed", "action-tags", "visual"}
    if prepared:
        runs = tuple(
            dict(
                run,
                status="pending",
                completedEligible=False,
                preparedPreview=True,
                videoUrl=views[run["id"]]["media"]["videoUrl"],
            )
            for run in runs
        )
    posts, reads = [], []
    timing = {
        "assetJobId": ASSET_JOB,
        "receiptSha256": RECEIPT,
        "projectId": PROJECT,
        "sampleCount": 60_000,
        "sampleRate": 24_000,
        "spans": [
            {"startSample": 0, "endSample": 24_000, "text": "攻击。\n"},
            {"startSample": 24_000, "endSample": 60_000, "text": ACTION if action else "采集。"},
        ],
    }
    job = {
        "jobId": ASSET_JOB,
        "kind": "narration",
        "status": "completed",
        "projectId": PROJECT,
        "narrationAsset": {
            "assetJobId": ASSET_JOB,
            "receiptSha256": RECEIPT,
            "voice": {key: VOICE[key] for key in ("voiceId", "description", "language")},
            "sampleCount": timing["sampleCount"],
            "sampleRate": timing["sampleRate"],
            "durationSeconds": 2.5,
            "captionCueCount": len(timing["spans"]),
            "text": ACTION_SCRIPT if action else SCRIPT_TEXT,
            "audioUrl": f"{JOB_PATH}/narration-files/narration.wav",
            "textUrl": f"{JOB_PATH}/narration-files/narration.txt",
            "licenseStatus": "unknown",
        },
    }

    if scenario == "damage":
        timing["spans"][1]["text"] = DAMAGE_LINE
        job["narrationAsset"]["text"] = "攻击。\n" + DAMAGE_LINE
    if scenario == "visual-long":
        timing["spans"] = [
            {"startSample": i * 12000, "endSample": (i + 1) * 12000, "text": line}
            for i, line in enumerate(LONG_LINES)
        ]
        job["narrationAsset"].update(text="".join(LONG_LINES), captionCueCount=len(LONG_LINES))

    def answer(route):
        request = route.request
        url = urlsplit(request.url)
        params = parse_qs(url.query)
        if scenario in {"visual", "visual-long"} and url.path in {
            "/api/runs",
            "/api/inspect",
            "/api/evidence",
            "/api/search-project",
            "/api/script-visual-review",
        }:
            route.continue_()
            return
        if request.method == "POST":
            posts.append((url.path, request.post_data_json))
            if url.path == NARRATIONS:
                route.fulfill(status=202, json={"jobId": ASSET_JOB})
            else:
                route.fulfill(status=409, json={"message": SAVE_ERROR})
        elif url.path == VOICES:
            reads.append(url.path)
            route.fulfill(json={"voices": [VOICE], "defaultVoiceId": VOICE["voiceId"]})
        elif url.path == JOB_PATH:
            reads.append(url.path)
            route.fulfill(json=job)
        elif url.path == TIMING_PATH:
            assert params == {"project": [PROJECT], "receipt": [RECEIPT]}
            reads.append(url.path)
            route.fulfill(json=timing)
        elif url.path == "/api/runs":
            route.fulfill(json={"runs": runs})
        elif url.path == "/api/inspect":
            reads.append(url.path)
            if prepared:
                route.fulfill(status=403, json={"message": "此素材尚无分析"})
                return
            view = views[params["run"][0]]
            if params["run"] == [runs[0]["id"]]:
                # The best literal match for the second line denies the action.
                negative = dict(
                    view["timeline"][1],
                    displayFacts=["飞行员一直坐在驾驶舱。"]
                    if action
                    else ["画面未显示采集或其他动作。"],
                    mechanicTags=["驾驶舱"] if action else ["采集"],
                )
                view = dict(view, timeline=[view["timeline"][0], negative])
            elif scenario == "damage":
                facts = ["累计伤害 DAMAGE 8425"]
                event = dict(view["timeline"][0], displayFacts=facts, observableFacts=facts)
                view = dict(view, timeline=[event])
            elif action:
                row = view["timeline"][0]
                facts = (
                    ["角色离开驾驶舱。"]
                    if scenario == "action-observed"
                    else ["座舱内指示灯闪烁。"]
                )
                view = dict(
                    view,
                    timeline=[
                        dict(
                            row,
                            displayFacts=facts,
                            observableFacts=facts,
                            mechanicTags=["离开驾驶舱"] if scenario == "action-tags" else [],
                        ),
                    ],
                )
            route.fulfill(json=view)
        elif url.path == "/api/evidence":
            assert params["project"] == [PROJECT]
            evidence = views[params["run"][0]]["evidence"]
            assert params["id"][0] in {row["id"] for row in evidence}
            route.fulfill(body=image, content_type="image/png")
        else:
            route.continue_()

    with workspace(root) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_context(viewport={"width": 1366, "height": 860}).new_page()
            page.route("**/api/**", answer)
            page.goto(f"{base}/studio")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            yield page, runs, posts, reads
        finally:
            browser.close()


def test_damage_study_preserves_script_and_matches_field_and_whole_number(script_first):
    page, runs, posts, _ = script_first
    result = page.evaluate(
        """async ([project,run])=>{
            const {findAll}=await import('/assets/studio/script-first.js');
            const {inspect}=await import('/assets/studio/api.js');
            const signal=new AbortController().signal;
            const view=await inspect(project,run.id,signal);
            async function look(text,fact,keyword='',damageStudy=true){
                const event={...view.timeline[0],displayFacts:[fact],observableFacts:[fact]};
                const trace=[],source={run,view:{...view,timeline:[event]}};
                const [hit]=await findAll(project,[source],[{text,keyword,frames:30}],signal,trace,{damageStudy});
                if(hit.text!==text||hit.keyword!==keyword)throw Error('script changed');
                return trace[0].outcome;
            }
            const fact='累计伤害 DAMAGE 8425';
            return [
                await look('累计伤害 DAMAGE 842',fact,'',false),
                await look('累计伤害 DAMAGE 842',fact),
                await look('累计伤害达到８，４２５点。',fact),
                await look('总伤害为8425','累计伤害达到8,425点'),
                await look('总伤害为8425','没有累计伤害达到8425点'),
                await look('累计伤害达到8,425点','单次伤害达到8425点'),
                await look('累计伤害达到8.425点','累计伤害达到8点'),
                await look('累计伤害达到8,42点','累计伤害达到8点'),
                await look('累计伤害达到8,425点，之后闪避',fact),
                await look('总伤害为8425',fact,'842'),
                await look('总伤害为8425',fact,'8425'),
                await look('累计伤害 DAMAGE 8425。',fact,'',false),
                await look('计数变成65。','计数变成650。','',false),
                await look('计数变成65。','计数变成65.5。','',false),
                await look('计数变成65.5。','计数变成65。','',false),
                await look('计数变成65.5。','计数变成65.5。','',false),
                await look('累计伤害达到８，４２５点。','累计伤害达到8点。','',false),
                await look('累计伤害达到８，４２５点。','累计伤害达到8425点。','',false),
                await look('累计伤害达到8425点。','累计伤害达到8,425点。','',false),
                await look('计数变成65。','计数变成65，打开背包。','',false),
            ];
        }""",
        [PROJECT, runs[0]],
    )
    assert result == [
        "noPhrase",
        "numberMismatch",
        "selected",
        "selected",
        "conflict",
        "numberMismatch",
        "unsupportedNumber",
        "unsupportedNumber",
        "unsupportedNumber",
        "noPhrase",
        "selected",
        "selected",
        "noPhrase",
        "noPhrase",
        "noPhrase",
        "selected",
        "noPhrase",
        "selected",
        "selected",
        "selected",
    ]
    assert not posts


@pytest.mark.parametrize("script_first", ["damage"], indirect=True)
def test_damage_retry_rechecks_value_after_reopening(script_first):
    page, runs, posts, _ = script_first
    expect = playwright.expect
    text = "攻击。\n" + DAMAGE_LINE

    def open_script():
        page.get_by_role("button", name="按稿找画面", exact=True).click()
        return page.get_by_role("dialog", name="按稿找画面")

    dialog = open_script()
    dialog.get_by_label("定稿正文", exact=True).fill(text)
    dialog.get_by_role("button", name="锁定稿件并找画面").click()
    shot = dialog.locator("[data-script-shot]").nth(1)
    expect(shot).to_contain_text("待补画面")
    retry = shot.get_by_role("button", name="按累计伤害 8425 重找")
    retry.click()
    expect(shot).to_contain_text("匹配「累计伤害 8425」")
    expect(shot).to_contain_text(runs[1]["sourceName"])
    expect(dialog.get_by_label("定稿正文", exact=True)).to_have_value(text)
    shot.get_by_role("button", name="换一段画面").click()
    expect(dialog).to_contain_text("已保留原画面")
    def reopen():
        page.reload()
        page.get_by_role("tab", name="剪辑", exact=True).click()
        restored = open_script()
        restored.get_by_role("button", name="恢复并核对已选画面").click()
        return restored

    reopen()
    expect(shot).to_contain_text("匹配「累计伤害 8425」")
    latest = page.evaluate(
        """async ([p,r]) => {
          const api=await import('/assets/studio/api.js');
          const view=await api.inspect(p,r,new AbortController().signal);
          const e=view.timeline[0];
          e.displayFacts=e.observableFacts=['累计伤害 DAMAGE 84250'];
          return view;
        }""",
        [PROJECT, runs[1]["id"]],
    )

    def change_number(route):
        route.fulfill(status=200, json=latest)

    page.route(f"**/api/inspect?*{runs[1]['id']}*", change_number)
    dialog = reopen()
    expect(shot).to_contain_text("待补画面")
    retry.click()
    expect(shot).to_contain_text("没有查到累计伤害为 8425")
    expect(dialog.get_by_role("button", name="生成带旁白首版")).to_be_disabled()
    assert [path for path, _ in posts] == [NARRATIONS]


def test_match_trace_preserves_choices_and_explains_gaps(script_first):
    page, runs, posts, _ = script_first
    trace = page.evaluate(
        """async ([project, run]) => {
            const {findAll} = await import('/assets/studio/script-first.js');
            const {inspect} = await import('/assets/studio/api.js');
            const signal = new AbortController().signal;
            const view = await inspect(project, run.id, signal);
            const rows = ['攻击。', '攻击。', '采集。', '学习园艺、烹饪。'].map(
                text => ({text, frames:30, keyword:''}));
            const trace = [];
            const a = await findAll(project, [{view,run}], rows, signal);
            const b = await findAll(project, [{view,run}], rows, signal, trace);
            if (JSON.stringify(a) !== JSON.stringify(b)) throw Error('changed picks');
            return trace;
        }""",
        [PROJECT, runs[0]],
    )
    assert [r["outcome"] for r in trace] == ["selected", "overlap", "conflict", "noPhrase"]
    assert trace[0]["unchecked"] == 1 and trace[0]["frameId"]
    assert trace[1]["overlaps"] == trace[2]["conflicts"] == 1
    assert trace[3]["term"] == "学习园艺"
    assert not posts


@pytest.mark.parametrize("script_first", ["action-gap", "action-tags"], indirect=True)
def test_script_first_does_not_substitute_a_shared_noun_or_tag_for_an_action(script_first):
    page, _runs, posts, _reads = script_first
    expect = playwright.expect
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面", exact=True)
    dialog.get_by_role("textbox", name="定稿正文", exact=True).fill(ACTION_SCRIPT)
    dialog.get_by_role("button", name="锁定稿件并找画面", exact=True).click()
    shots = dialog.locator("[data-script-shot]")
    expect(shots.first).to_contain_text("匹配「攻击」")
    expect(shots.nth(1)).to_contain_text("待补画面")
    expect(dialog.get_by_role("button", name="生成带旁白首版", exact=True)).to_be_disabled()
    assert [url for url, _ in posts] == [NARRATIONS]
    # An explicit object keyword still lets the user review that object's frame.
    shots.nth(1).get_by_role("textbox", name="第 2 段画面关键词").fill("驾驶舱")
    shots.nth(1).get_by_role("button", name="重找第 2 段", exact=True).click()
    expect(shots.nth(1)).to_contain_text("匹配「驾驶舱」")


@pytest.mark.parametrize("script_first", ["action-observed"], indirect=True)
def test_script_first_prefers_a_complete_phrase_confirmed_by_a_frame(script_first):
    page, runs, posts, _reads = script_first
    expect = playwright.expect
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面", exact=True)
    dialog.get_by_role("textbox", name="定稿正文", exact=True).fill(ACTION_SCRIPT)
    dialog.get_by_role("button", name="锁定稿件并找画面", exact=True).click()
    shot = dialog.locator("[data-script-shot='2']")
    expect(shot).to_contain_text("匹配「离开驾驶舱」")
    expect(shot).to_contain_text(runs[1]["sourceName"])
    expect(shot.get_by_role("img", name="匹配采样帧")).to_be_visible()
    expect(dialog.get_by_role("button", name="生成带旁白首版", exact=True)).to_be_enabled()
    assert [url for url, _ in posts] == [NARRATIONS]


def test_script_first_confirms_timed_footage_only_after_review(script_first):
    page, runs, posts, reads = script_first
    expect = playwright.expect
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面", exact=True)
    script = dialog.get_by_role("textbox", name="定稿正文", exact=True)
    generate = dialog.get_by_role("button", name="生成带旁白首版", exact=True)
    script.fill(SCRIPT_TEXT)
    dialog.get_by_role("button", name="锁定稿件并找画面", exact=True).click()

    shots = dialog.locator("[data-script-shot]")
    expect(shots).to_have_count(2)
    expect(generate).to_be_enabled()
    assert VOICES in reads and reads.index(VOICES) < reads.index(JOB_PATH)
    assert reads.index(JOB_PATH) < reads.index(TIMING_PATH)
    [(path, narration)] = posts
    assert path == NARRATIONS
    assert narration["projectId"] == PROJECT
    assert narration["voiceId"] == VOICE["voiceId"]
    assert narration["text"] == SCRIPT_TEXT
    assert "costConfirmationYuan" not in narration

    for shot, run in zip(shots.all(), runs, strict=True):
        expect(shot).to_contain_text(run["sourceName"])
        expect(shot).to_contain_text(re.compile(r"\d+(?:\.\d+|:\d+)\s*[秒–—~～至-]"))
    selected = shots.all_text_contents()
    keyword = dialog.get_by_role("textbox", name="第 2 段画面关键词", exact=True)
    find_again = dialog.get_by_role("button", name="重找第 2 段", exact=True)
    keyword.fill("火箭发射")
    find_again.click()
    expect(shots.nth(1)).to_contain_text("画面描述中没找到「火箭发射」")
    expect(generate).to_be_disabled()
    expect(shots.first).to_have_text(selected[0])

    keyword.fill("攻击")
    expect(shots.nth(1)).not_to_contain_text("火箭发射")
    find_again.click()
    expect(shots.nth(1)).to_contain_text("与其他段落重叠")
    expect(shots.first).to_have_text(selected[0])
    assert "overlap" not in page.evaluate("JSON.stringify(localStorage)")

    keyword.fill("采集")
    find_again.click()
    expect(generate).to_be_enabled()
    expect(shots).to_have_text(selected)
    assert [path for path, _ in posts] == [NARRATIONS]

    with page.expect_response(f"**{MANUAL_PLAN}") as saved:
        generate.click()
    assert saved.value.status == 409
    assert [path for path, _ in posts] == [NARRATIONS, MANUAL_PLAN]
    payload = saved.value.request.post_data_json
    assert payload["projectId"] == PROJECT
    for clip, run, duration in zip(payload["clips"], runs, (1_000_000, 1_500_000), strict=True):
        assert clip["runId"] == run["id"]
        assert clip["sourceSha256"] == run["sourceSha256"]
        assert clip["endUs"] - clip["startUs"] == duration
    expect(dialog.get_by_text(SAVE_ERROR, exact=True)).to_be_visible()
    expect(script).to_have_value(SCRIPT_TEXT)
    expect(shots).to_have_text(selected)
    expect(generate).to_be_enabled()


def test_script_first_reload_retries_same_confirmation_and_reuses_voice(script_first):
    page, _, posts, _ = script_first
    dialog = page.get_by_role("dialog", name="按稿找画面")
    for attempt in range(2):
        if attempt:
            page.reload()
            page.get_by_role("tab", name="剪辑", exact=True).click()
        page.get_by_role("button", name="按稿找画面", exact=True).click()
        dialog.get_by_label("定稿正文", exact=True).fill(SCRIPT_TEXT)
        dialog.get_by_role("button", name="锁定稿件并找画面").click()
        dialog.get_by_role("button", name="生成带旁白首版").click()
        playwright.expect(dialog.get_by_text(SAVE_ERROR, exact=True)).to_be_visible()
    assert [path for path, _ in posts] == [NARRATIONS, MANUAL_PLAN, MANUAL_PLAN]
    assert posts[1] == posts[2]


def test_script_first_one_broken_source_keeps_the_other_shot(script_first):
    page, runs, posts, _ = script_first

    def reject_image(route):
        if parse_qs(urlsplit(route.request.url).query)["run"] == [runs[1]["id"]]:
            route.fulfill(body=b"broken", content_type="image/png")
        else:
            route.fallback()

    page.route("**/api/evidence?*", reject_image)
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面")
    dialog.get_by_label("定稿正文", exact=True).fill(SCRIPT_TEXT)
    dialog.get_by_role("button", name="锁定稿件并找画面").click()
    shots = dialog.locator("[data-script-shot]")
    playwright.expect(shots.first).to_contain_text(runs[0]["sourceName"])
    playwright.expect(shots.nth(1)).to_contain_text("待补画面")
    playwright.expect(shots.nth(1)).to_contain_text("采样帧打不开")
    playwright.expect(dialog.get_by_role("button", name="生成带旁白首版")).to_be_disabled()
    assert [path for path, _ in posts] == [NARRATIONS]


@pytest.mark.parametrize("script_first", ["prepared"], indirect=True)
def test_script_first_manually_fills_unanalyzed_footage_at_measured_lengths(script_first):
    page, runs, posts, reads = script_first
    expect = playwright.expect
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面", exact=True)
    dialog.get_by_label("定稿正文", exact=True).fill(SCRIPT_TEXT)
    dialog.get_by_role("button", name="锁定稿件并找画面", exact=True).click()

    shots = dialog.locator("[data-script-shot]")
    expect(shots.filter(has_text="待补画面")).to_have_count(2)
    generate = dialog.get_by_role("button", name="生成带旁白首版", exact=True)
    expect(generate).to_be_disabled()
    adopt = page.get_by_role("button", name="采用这段原片", exact=True)

    shots.first.get_by_role("button", name="手动选画面", exact=True).click()
    page.get_by_label("第 1 段来源录像", exact=True).select_option(runs[0]["id"])
    page.get_by_label("第 1 段入点秒", exact=True).fill("1.250")
    expect(shots.first.get_by_text("按本句旁白取到 2.250 秒。", exact=True)).to_be_visible()
    adopt.click()
    expect(shots.first).not_to_contain_text("待补画面")
    expect(shots.first).to_contain_text(runs[0]["sourceName"])
    expect(generate).to_be_disabled()

    shots.nth(1).get_by_role("button", name="手动选画面", exact=True).click()
    source = page.get_by_label("第 2 段来源录像", exact=True)
    start = page.get_by_label("第 2 段入点秒", exact=True)
    source.select_option(runs[0]["id"])
    start.fill("12.250")
    expect(shots.nth(1)).to_contain_text("超出了原片范围")
    expect(adopt).to_be_disabled()
    start.fill("1.500")
    expect(shots.nth(1)).to_contain_text("原片区间重叠")
    expect(adopt).to_be_disabled()
    expect(generate).to_be_disabled()

    source.select_option(runs[1]["id"])
    end = page.get_by_label("第 2 段出点秒", exact=True)
    end.fill("5.750")
    expect(start).to_have_value("4.25")
    start.fill("4.250")
    expect(end).to_have_value("5.75")
    expect(shots.nth(1).get_by_text("按本句旁白取到 5.750 秒。", exact=True)).to_be_visible()
    adopt.click()
    expect(shots.nth(1)).not_to_contain_text("待补画面")
    expect(shots.nth(1)).to_contain_text(runs[1]["sourceName"])
    expect(generate).to_be_enabled()
    assert [path for path, _ in posts] == [NARRATIONS]

    with page.expect_response(f"**{MANUAL_PLAN}") as saved:
        generate.click()
    assert saved.value.status == 409
    assert [path for path, _ in posts] == [NARRATIONS, MANUAL_PLAN]
    assert "/api/inspect" not in reads
    payload = saved.value.request.post_data_json
    assert payload["projectId"] == PROJECT
    assert payload["clips"] == [
        {
            "runId": run["id"],
            "sourceSha256": run["sourceSha256"],
            "startUs": start_us,
            "endUs": end_us,
        }
        for run, (start_us, end_us) in zip(
            runs, ((1_250_000, 2_250_000), (4_250_000, 5_750_000)), strict=True
        )
    ]


def _lock_script(page):
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面")
    dialog.get_by_label("定稿正文", exact=True).fill(SCRIPT_TEXT)
    dialog.get_by_role("button", name="锁定稿件并找画面").click()
    playwright.expect(dialog.locator("[data-script-shot]")).to_have_count(2)
    return dialog


def _reopen_script(page):
    page.reload()
    page.get_by_role("tab", name="剪辑", exact=True).click()
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面")
    playwright.expect(dialog.get_by_label("定稿正文", exact=True)).to_have_value(SCRIPT_TEXT)
    return dialog


def test_restore_rechecks_picks_and_keeps_gaps_without_new_recording(script_first):
    page, runs, posts, reads = script_first
    dialog = _lock_script(page)
    keyword = dialog.get_by_label("第 2 段画面关键词")
    keyword.fill("采集")
    dialog.get_by_role("button", name="重找第 2 段").click()
    generate = dialog.get_by_role("button", name="生成带旁白首版")
    playwright.expect(generate).to_be_enabled()
    previous = dialog.locator("[data-script-shot]").all_text_contents()
    reads.clear()
    _reopen_script(page)
    assert TIMING_PATH not in reads
    restore = dialog.get_by_role("button", name="恢复并核对已选画面")
    restore.click()
    playwright.expect(generate).to_be_enabled()
    playwright.expect(keyword).to_have_value("采集")
    playwright.expect(dialog.locator("[data-script-shot]")).to_have_text(previous)
    assert JOB_PATH in reads and TIMING_PATH in reads

    def reject_second_frame(route):
        if parse_qs(urlsplit(route.request.url).query)["run"] == [runs[1]["id"]]:
            route.fulfill(body=b"broken", content_type="image/png")
        else:
            route.fallback()

    page.route("**/api/evidence?*", reject_second_frame)
    _reopen_script(page)
    restore.click()
    playwright.expect(dialog.get_by_role("status")).to_contain_text("1 段原画面无法核对")
    playwright.expect(dialog.locator("[data-script-shot]").first).to_have_text(previous[0])
    playwright.expect(dialog.locator("[data-script-shot]").last).to_contain_text("待补画面")
    playwright.expect(generate).to_be_disabled()
    assert [path for path, _ in posts] == [NARRATIONS]


def test_restore_keeps_text_but_rejects_changed_recording(script_first):
    page, _, posts, reads = script_first
    dialog = _lock_script(page)
    reads.clear()
    page.route(
        f"**{JOB_PATH}", lambda route: route.fulfill(json={"status": "completed", "jobId": "other"})
    )
    _reopen_script(page)
    dialog.get_by_role("button", name="恢复并核对已选画面").click()
    playwright.expect(dialog.get_by_role("status")).to_contain_text("仅保留正文")
    playwright.expect(dialog.get_by_label("定稿正文", exact=True)).to_have_value(SCRIPT_TEXT)
    playwright.expect(dialog.locator("[data-script-shot]")).to_have_count(0)
    assert TIMING_PATH not in reads
    assert [path for path, _ in posts] == [NARRATIONS]


@pytest.mark.parametrize("script_first", ["prepared"], indirect=True)
def test_manual_pick_and_unfilled_slot_survive_without_inspection(script_first):
    page, runs, posts, reads = script_first
    dialog = _lock_script(page)
    first = dialog.locator("[data-script-shot]").first
    first.get_by_role("button", name="手动选画面").click()
    page.get_by_label("第 1 段来源录像").select_option(runs[0]["id"])
    page.get_by_label("第 1 段入点秒").fill("1.250")
    page.get_by_role("button", name="采用这段原片").click()
    _reopen_script(page)
    dialog.get_by_role("button", name="恢复并核对已选画面").click()
    playwright.expect(first).to_contain_text("1.250–2.250 秒 · 手动选段")
    playwright.expect(dialog.locator("[data-script-shot]").last).to_contain_text("待补画面")
    playwright.expect(dialog.get_by_role("button", name="生成带旁白首版")).to_be_disabled()
    assert "/api/inspect" not in reads
    assert [path for path, _ in posts] == [NARRATIONS]


def test_unlocked_draft_does_not_overwrite_newer_browser_text(script_first):
    page, _, posts, _ = script_first
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面")
    editor = dialog.get_by_label("定稿正文", exact=True)
    editor.fill(SCRIPT_TEXT)
    _reopen_script(page)
    page.evaluate("""() => {
        const key = Object.keys(localStorage).find(key => key.startsWith("studio-script-first-v1:"));
        localStorage.setItem(key, JSON.stringify({key, text:"另一窗口的定稿"}));
    }""")
    editor.fill("较旧窗口的修改")
    playwright.expect(dialog).to_contain_text("其他窗口已更新草稿，未覆盖")
    page.reload()
    page.get_by_role("tab", name="剪辑", exact=True).click()
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    playwright.expect(editor).to_have_value("另一窗口的定稿")
    assert not posts


@pytest.mark.parametrize("script_first", ["prepared"], indirect=True)
def test_script_first_explains_host_and_material_blocks_without_losing_script(
    script_first, monkeypatch
):
    from types import SimpleNamespace

    from gamingcreator.infrastructure import sapi_narration

    page, _, posts, _ = script_first
    expect = playwright.expect
    monkeypatch.setattr(sapi_narration, "sys", SimpleNamespace(platform="linux"))
    # Exercise the real voice endpoint once; retry with cloud-only and finally a free voice.
    page.route("**" + VOICES, lambda route: route.continue_(), times=1)
    with page.expect_response(lambda r: urlsplit(r.url).path == VOICES) as response:
        page.get_by_role("button", name="按稿找画面", exact=True).click()
    assert response.value.status == 503
    assert response.value.json()["code"] == "narration.windows_required"
    dialog = page.get_by_role("dialog", name="按稿找画面", exact=True)
    script = dialog.get_by_label("定稿正文", exact=True)
    lock = dialog.get_by_role("button", name="锁定稿件并找画面", exact=True)
    retry = dialog.get_by_role("button", name="重新读取本机音色", exact=True)
    expect(dialog).to_contain_text("暂无可用的画面分析结果")
    expect(dialog).to_contain_text("逐句手动选画面")
    expect(dialog).to_contain_text("这里不会自动提交分析")
    expect(dialog.get_by_role("alert")).to_contain_text("工作台服务未运行在 Windows 上")
    script.fill(SCRIPT_TEXT)
    expect(lock).to_be_disabled()
    page.route(
        "**" + VOICES,
        lambda route: route.fulfill(json={"voices": [dict(VOICE, paid=True)]}),
        times=1,
    )
    retry.click()
    expect(dialog.get_by_role("alert")).to_contain_text("未找到可用的免费本机音色")
    expect(lock).to_be_disabled()
    expect(script).to_have_value(SCRIPT_TEXT)
    retry.click()
    expect(lock).to_be_enabled()
    expect(dialog.get_by_role("alert")).to_have_count(0)
    expect(script).to_have_value(SCRIPT_TEXT)
    assert not posts


REUSE_JOB = "e" * 32
REUSE_PLAN = "f" * 32
REUSE_WORK = "1" * 32


def _mounted_recording(script_first):
    page, runs, posts, reads = script_first
    editor = {
        "parentJobId": REUSE_JOB,
        "planId": "manual",
        "rootReceiptSha256": "a" * 64,
        "expectedParentReceiptSha256": "b" * 64,
        "ancestry": [{"kind": "plan", "jobId": REUSE_PLAN, "planId": "manual"}],
        "narration": {
            "assetJobId": ASSET_JOB,
            "receiptSha256": RECEIPT,
            "startFrame": 21,
            "gainDb": -6,
            "ducking": "narration-v1",
        },
        "narrationAsset": page.evaluate(
            "async url => (await (await fetch(url)).json()).narrationAsset", JOB_PATH
        ),
    }
    reads.clear()
    owner = {REUSE_JOB: REUSE_WORK, REUSE_PLAN: REUSE_WORK}

    def scope(route):
        query = parse_qs(urlsplit(route.request.url).query)
        assert query["projectId"] == [PROJECT]
        route.fulfill(json={"workId": owner[query["jobId"][0]]})

    page.route("**/api/creation/work-scope?*", scope)
    page.route(f"**/jobs/{REUSE_JOB}/edit?*", lambda route: route.fulfill(json=editor))

    def mount():
        page.evaluate(
            """async props => {
                const {h, render} = await import('/assets/vendor/preact.module.js');
                const {ScriptFirst} = await import('/assets/studio/script-first.js');
                const old = document.getElementById("reuse-component");
                if (old) {render(null, old); old.remove();}
                const node = document.createElement("div");
                node.id = "reuse-component";
                document.body.prepend(node);
                render(h(ScriptFirst, props), node);
            }""",
            {"project": PROJECT, "workId": REUSE_WORK, "runs": runs, "savedEditor": editor},
        )
        page.locator("#reuse-component #script-first").click()
        return page.get_by_role("dialog", name="按稿找画面")

    return mount, editor, owner


def test_reuse_saved_narration_rechecks_work_version_and_samples_before_any_write(script_first):
    page, _, posts, reads = script_first
    mount, editor, owner = _mounted_recording(script_first)
    dialog = mount()
    expect = playwright.expect
    text = dialog.get_by_label("定稿正文", exact=True)
    load = dialog.get_by_role("button", name="带入当前版本旁白正文")
    reuse = dialog.get_by_role("button", name="复用当前版本旁白找画面")
    expect(reuse).to_be_disabled()
    load.click()
    expect(text).to_have_value(SCRIPT_TEXT)
    text.fill(SCRIPT_TEXT + " ")
    expect(reuse).to_be_disabled()
    expect(load).to_have_count(0)
    expect(dialog).to_contain_text("正文与原录音不一致")
    text.fill(SCRIPT_TEXT)
    reuse.click()
    expect(dialog.locator("[data-script-shot]")).to_have_count(2)
    expect(dialog).to_contain_text("从第 0 秒开始、增益 0 dB")
    save = dialog.get_by_role("button", name="生成带旁白首版")
    expect(save).to_be_enabled()
    assert reads.count(TIMING_PATH) == 1 and VOICES not in reads and not posts
    status = dialog.get_by_role("status")
    for job in owner:
        owner[job] = "other"
        save.click()
        expect(status).to_contain_text("原版本不属于当前作品")
        expect(save).to_be_enabled()
        owner[job] = REUSE_WORK
    editor["narration"]["startFrame"] += 1
    save.click()
    expect(status).to_contain_text("旁白绑定已变化")
    editor["narration"]["startFrame"] -= 1
    # One sample earlier rounds to the very same output frame. Comparing
    # frame counts alone would incorrectly accept this stale binding.
    timing = {
        "projectId": PROJECT,
        "assetJobId": ASSET_JOB,
        "receiptSha256": RECEIPT,
        "sampleRate": 24_000,
        "sampleCount": 60_000,
        "spans": [
            {"text": "攻击。\n", "startSample": 0, "endSample": 23_999},
            {"text": "采集。", "startSample": 23_999, "endSample": 60_000},
        ],
    }
    page.route(f"**{TIMING_PATH}?*", lambda route: route.fulfill(json=timing), times=1)
    save.click()
    expect(status).to_contain_text("原版本或逐句时长已变化")
    timing["spans"][0]["endSample"] = timing["spans"][1]["startSample"] = 1
    page.route(f"**{TIMING_PATH}?*", lambda route: route.fulfill(json=timing), times=1)
    save.click()
    expect(status).to_contain_text("句子不足一帧")
    expect(text).to_have_value(SCRIPT_TEXT)
    assert not posts
    save.click()
    expect(status).to_contain_text(SAVE_ERROR)
    assert [path for path, _ in posts] == [MANUAL_PLAN]
    assert posts[0][1]["workId"] == REUSE_WORK
    assert VOICES not in reads


def test_reuse_draft_survives_mismatched_parent_and_refuses_stale_window(script_first):
    page, _, posts, reads = script_first
    mount, editor, _ = _mounted_recording(script_first)
    dialog = mount()
    dialog.get_by_role("button", name="带入当前版本旁白正文").click()
    dialog.get_by_role("button", name="复用当前版本旁白找画面").click()
    expect = playwright.expect
    expect(dialog.locator("[data-script-shot]")).to_have_count(2)
    parent = editor["expectedParentReceiptSha256"]
    editor["expectedParentReceiptSha256"] = "9" * 64
    dialog = mount()
    restore = dialog.get_by_role("button", name="恢复并核对已选画面")
    restore.click()
    expect(dialog.get_by_role("status")).to_contain_text("原版本或逐句时长已变化")
    expect(dialog.get_by_label("定稿正文", exact=True)).to_have_value(SCRIPT_TEXT)
    expect(dialog.locator("[data-script-shot]")).to_have_count(0)
    editor["expectedParentReceiptSha256"] = parent
    dialog = mount()
    restore.click()
    expect(dialog.locator("[data-script-shot]")).to_have_count(2)
    page.evaluate("""() => {
        const key = Object.keys(localStorage).find(key => key.startsWith("studio-script-first-v1:"));
        localStorage.setItem(key, JSON.stringify({key, text:"其他窗口"}));
    }""")
    dialog.get_by_role("button", name="生成带旁白首版").click()
    expect(dialog.get_by_role("status")).to_contain_text("按稿草稿已变化")
    expect(mount().get_by_label("定稿正文", exact=True)).to_have_value("其他窗口")
    assert VOICES not in reads and not posts


@pytest.mark.parametrize("phase", ["lock", "inspect", "recording", "restore", "save", "clear"])
def test_other_tab_cannot_advance_an_outdated_script(script_first, phase):
    page, _, posts, _ = script_first
    other = page.context.new_page()
    other.goto(page.url.split("/studio")[0] + "/assets/studio/script_drafts.js")

    def edit(route=None):
        other.evaluate(
            """clear => {
            const key = Object.keys(localStorage).find(key => key.startsWith("studio-script-first-v1:"));
            if (!key) throw Error("missing draft");
            if (clear) localStorage.removeItem(key);
            else localStorage.setItem(key,JSON.stringify({key,text:"另一窗口的定稿"}));
        }""",
            phase == "clear",
        )
        if route:
            route.fallback()

    if phase in ("lock", "inspect", "recording"):
        page.get_by_role("button", name="按稿找画面", exact=True).click()
        dialog = page.get_by_role("dialog", name="按稿找画面")
        dialog.get_by_label("定稿正文", exact=True).fill(SCRIPT_TEXT)
        if phase == "lock":
            edit()
        else:
            path = "**/api/inspect?*" if phase == "inspect" else f"**{TIMING_PATH}?*"
            page.route(path, edit, times=1)
        dialog.get_by_role("button", name="锁定稿件并找画面").click()
    else:
        dialog = _lock_script(page)
        if phase == "restore":
            _reopen_script(page)
            page.route(f"**{TIMING_PATH}?*", edit, times=1)
            dialog.get_by_role("button", name="恢复并核对已选画面").click()
        else:
            edit()
            dialog.get_by_role("button", name="生成带旁白首版").click()
    status = dialog.get_by_role("status")
    playwright.expect(status).to_contain_text("按稿草稿已变化")
    if phase == "recording":
        playwright.expect(status).to_contain_text("录音已生成")
    playwright.expect(dialog.get_by_label("定稿正文", exact=True)).to_have_value(SCRIPT_TEXT)
    playwright.expect(dialog.locator("[data-script-shot]")).to_have_count(
        2 if phase in ("save", "clear") else 0
    )
    assert [path for path, _ in posts] == ([] if phase in ("lock", "inspect") else [NARRATIONS])
    assert other.evaluate("""() => Object.keys(localStorage)
        .filter(k=>k.startsWith("studio-script-first-v1:")).map(k=>JSON.parse(localStorage[k]).text)
    """) == ([] if phase == "clear" else ["另一窗口的定稿"])


def test_unreadable_script_storage_does_not_clear_input_or_start_synthesis(script_first):
    page, _, posts, _ = script_first
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面")
    editor = dialog.get_by_label("定稿正文", exact=True)
    editor.fill(SCRIPT_TEXT)
    page.evaluate("""() => {
        const get = Storage.prototype.getItem;
        Storage.prototype.getItem = function(k) {
            if(k.startsWith("studio-script-first-v1:")) throw new DOMException("denied");
            return get.call(this,k);
        };
    }""")
    dialog.get_by_role("button", name="锁定稿件并找画面").click()
    playwright.expect(dialog.get_by_role("status")).to_contain_text("恢复本地存储后刷新")
    playwright.expect(editor).to_have_value(SCRIPT_TEXT)
    assert not posts


@pytest.mark.parametrize("stage", ["plan", "revision"])
def test_changed_script_after_submission_keeps_new_draft_and_stops_next_effect(script_first, stage):
    page, _, posts, _ = script_first
    dialog = _lock_script(page)
    plan, revision = "a" * 32, "b" * 32
    details = {}
    paths = []

    def accept(route):
        path = urlsplit(route.request.url).path
        payload = route.request.post_data_json
        paths.append(path)
        is_plan = path == MANUAL_PLAN
        if is_plan:
            details.update(
                fps=30,
                planId="manual",
                expectedParentReceiptSha256="e" * 64,
                clips=[
                    dict(
                        clip,
                        clipId=f"clip{i}",
                        outputStartFrame=i * 30,
                        outputFrames=30 if not i else 45,
                    )
                    for i, clip in enumerate(payload["clips"])
                ],
            )
        else:
            details["narration"] = payload["narration"]
            for clip, saved in zip(details["clips"], payload["clips"], strict=True):
                clip["transitionIn"] = saved["transitionIn"]
        if is_plan == (stage == "plan"):
            page.evaluate("""() => {
                const key = Object.keys(localStorage).find(k => k.startsWith("studio-script-first-v1:"));
                localStorage.setItem(key,JSON.stringify({key,text:"更新后的正文"}));
            }""")
        route.fulfill(status=202, json={"jobId": plan if is_plan else revision})

    def read(route):
        path = urlsplit(route.request.url).path
        job = plan if plan in path else revision
        if path.endswith("/edit"):
            route.fulfill(json={**details, "parentJobId": job})
        else:
            route.fulfill(
                json={
                    "jobId": job,
                    "projectId": PROJECT,
                    "status": "completed",
                    "kind": "plan" if job == plan else "revision",
                    "parentJobId": plan,
                }
            )

    revisions = "/api/creation/revisions"
    page.route(f"**{MANUAL_PLAN}", accept)
    page.route(f"**{revisions}", accept)
    page.route("**/api/creation/work-scope?*", lambda route: route.fulfill(json={"workId": None}))
    for job in (plan, revision):
        page.route(f"**/api/creation/jobs/{job}*", read)
        page.route(f"**/api/creation/jobs/{job}/edit?*", read)

    dialog.get_by_role("button", name="生成带旁白首版").click()
    expected = "镜头方案已登记，未附加录音" if stage == "plan" else "带旁白首版已生成，未自动打开"
    playwright.expect(dialog.get_by_role("status")).to_contain_text(expected)
    assert paths == ([MANUAL_PLAN] if stage == "plan" else [MANUAL_PLAN, revisions])
    assert [path for path, _ in posts] == [NARRATIONS]
    playwright.expect(dialog.get_by_label("定稿正文", exact=True)).to_have_value(SCRIPT_TEXT)
    page.reload()
    page.get_by_role("tab", name="剪辑", exact=True).click()
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    playwright.expect(dialog.get_by_label("定稿正文", exact=True)).to_have_value("更新后的正文")


def _fill_box(dialog):
    box = dialog.locator(".script-fill")
    box.locator("summary").click()
    return box


@pytest.mark.parametrize("script_first", ["prepared"], indirect=True)
def test_fill_preview_uses_checked_order_is_draft_only_and_reopens(script_first):
    page, runs, posts, reads = script_first
    expect = playwright.expect
    dialog = _lock_script(page)
    box = _fill_box(dialog)
    box.get_by_role("checkbox").nth(1).check()
    box.get_by_role("checkbox").first.check()
    box.get_by_label("来源 1 入点秒").fill("3.125001")
    box.get_by_label("来源 1 截止秒").fill("4.125001")
    box.get_by_label("来源 2 入点秒").fill("11.5")
    box.get_by_role("button", name="预览顺序填空").click()
    preview = box.get_by_label("顺序填空预览")
    expect(preview).to_contain_text("拟填 2 镜")
    expect(preview).to_contain_text("3.125001–4.125001")
    expect(preview).to_contain_text("11.5–13")
    shots = dialog.locator("[data-script-shot]")
    expect(shots.filter(has_text="待补画面")).to_have_count(2)
    box.get_by_label("来源 2 入点秒").fill("11.500001")
    expect(preview).to_have_count(0)
    box.get_by_role("button", name="预览顺序填空").click()
    expect(preview).to_contain_text("仍缺 1 镜")
    box.get_by_label("来源 2 入点秒").fill("11.5")
    box.get_by_role("button", name="预览顺序填空").click()
    preview.get_by_role("button", name="采用顺序填空").click()
    expect(shots.filter(has_text="顺序填空（非语义）")).to_have_count(2)
    assert [p for p, _ in posts] == [NARRATIONS]
    assert "/api/inspect" not in reads
    dialog = _reopen_script(page)
    dialog.get_by_role("button", name="恢复并核对已选画面").click()
    shots = dialog.locator("[data-script-shot]")
    expect(shots.filter(has_text="顺序填空（非语义）")).to_have_count(2)
    expect(shots.first).to_contain_text(runs[1]["sourceName"])
    expect(shots.last).to_contain_text(runs[0]["sourceName"])
    with page.expect_response(f"**{MANUAL_PLAN}") as saved:
        dialog.get_by_role("button", name="生成带旁白首版").click()
    clips = saved.value.request.post_data_json["clips"]
    assert [(c["runId"], c["startUs"], c["endUs"]) for c in clips] == [
        (runs[1]["id"], 3_125_001, 4_125_001),
        (runs[0]["id"], 11_500_000, 13_000_000),
    ]
    assert [p for p, _ in posts] == [NARRATIONS, MANUAL_PLAN]
    assert "/api/inspect" not in reads


@pytest.mark.parametrize("script_first", ["prepared"], indirect=True)
def test_later_manual_choice_survives_an_earlier_gap_and_cancel(script_first):
    page, runs, posts, reads = script_first
    dialog = _lock_script(page)
    shots = dialog.locator("[data-script-shot]")
    shots.last.get_by_role("button", name="手动选画面").click()
    page.get_by_label("第 2 段来源录像").select_option(runs[0]["id"])
    page.get_by_label("第 2 段入点秒").fill("0.5")
    page.get_by_role("button", name="采用这段原片").click()
    box = _fill_box(dialog)
    box.get_by_role("checkbox").first.check()
    box.get_by_role("button", name="预览顺序填空").click()
    playwright.expect(box.get_by_label("顺序填空预览")).to_contain_text("2–3 秒")
    box.get_by_role("button", name="取消填空").click()
    playwright.expect(box.get_by_role("button", name="采用顺序填空")).to_have_count(0)
    playwright.expect(shots.first).to_contain_text("待补画面")
    box.get_by_role("checkbox").first.check()
    box.get_by_role("button", name="预览顺序填空").click()
    box.get_by_role("button", name="采用顺序填空").click()
    playwright.expect(shots.first).to_contain_text("2.000–3.000 秒 · 顺序填空")
    playwright.expect(shots.last).to_contain_text("0.500–2.000 秒 · 手动选段")
    assert [p for p, _ in posts] == [NARRATIONS]
    assert "/api/inspect" not in reads


@pytest.mark.parametrize("script_first", ["prepared"], indirect=True)
@pytest.mark.parametrize(
    "change", ["other_tab", "source", "timing", "one_sample", "duration", "media"]
)
def test_recheck_before_filling_preserves_prior_draft(script_first, change):
    page, runs, posts, _ = script_first
    dialog = _lock_script(page)
    box = _fill_box(dialog)
    box.get_by_role("checkbox").first.check()
    box.get_by_role("button", name="预览顺序填空").click()
    if change == "source":
        page.route(
            "**/api/runs?*",
            lambda route: route.fulfill(json={"runs": [dict(runs[0], removed=True), runs[1]]}),
        )
    elif change in ("duration", "media"):
        changed = dict(runs[0])
        if change == "duration":
            changed["durationUs"] -= 1
        else:
            changed["mediaId"] = "x" * 64
        page.route("**/api/runs?*", lambda route: route.fulfill(json={"runs": [changed, runs[1]]}))
    elif change == "one_sample":
        page.route(
            f"**{TIMING_PATH}?*",
            lambda route: route.fulfill(
                json={
                    "assetJobId": ASSET_JOB,
                    "receiptSha256": RECEIPT,
                    "projectId": PROJECT,
                    "sampleRate": 24000,
                    "sampleCount": 60000,
                    "spans": [
                        {"text": "攻击。\n", "startSample": 0, "endSample": 23999},
                        {"text": "采集。", "startSample": 23999, "endSample": 60000},
                    ],
                }
            ),
        )
    elif change == "timing":
        page.route(
            f"**{TIMING_PATH}?*", lambda route: route.fulfill(json={"sampleRate": 1, "spans": []})
        )
    else:
        other = page.context.new_page()
        other.goto(page.url.split("/studio")[0] + "/assets/studio/script_drafts.js")
        other.evaluate("""() => {
            const key = Object.keys(localStorage).find(k=>k.startsWith('studio-script-first-v1:'));
            localStorage.setItem(key,JSON.stringify({key,text:"另一窗口的定稿"}));
        }""")
    snapshot = "() => JSON.stringify(Object.entries(localStorage).filter(([k])=>k.startsWith('studio-script-first-v1:')))"
    original = page.evaluate(snapshot)
    box.get_by_role("button", name="采用顺序填空").click()
    playwright.expect(dialog.locator(".script-status")).to_contain_text(
        {
            "source": "来源已变化",
            "timing": "无法核对",
            "other_tab": "草稿已变化",
            "one_sample": "逐句时钟已变化",
            "duration": "来源已变化",
            "media": "来源或可用区间已变化",
        }[change]
    )
    playwright.expect(
        dialog.locator("[data-script-shot]").filter(has_text="待补画面")
    ).to_have_count(2)
    assert original == page.evaluate(snapshot)
    assert [p for p, _ in posts] == [NARRATIONS]


def test_fill_exact_microseconds_same_source_across_runs_and_skips_unfillable(script_first):
    page, runs, posts, _ = script_first
    result = page.evaluate(
        """async runs=>{
        const {orderedFill}=await import('/assets/studio/script_fill.js');
        const [a,b]=runs, other={...a,id:'f'.repeat(32)};
        const pick={clip:{runId:other.id,sourceSha256:a.sourceSha256,startUs:0,endUs:1000000},fact:"保留原观察"};
        const rows=[{startFrame:0,frames:1},{startFrame:1,frames:30,choice:pick},
            {startFrame:31,frames:2},{startFrame:33,frames:1}];
        const select={id:a.id,start:"0",end:"1.1"};
        const plan=orderedFill(rows,[a,b,other],[select],30);
        const out=[plan.gaps,plan.additions.map(r=>[r.clip.startUs,r.clip.endUs]),plan.rows[1].choice===pick];
        const exact=orderedFill(rows,[a,b,other],[{...select,end:"1.100001"}],30);
        out.push(exact.additions.map(r=>r.clip.endUs));
        try {orderedFill(rows,[a,b,other],[select,{...select,id:other.id}],30);}
        catch(error){out.push(error.message);}
        return out;
    }""",
        runs,
    )
    assert result[:4] == [
        [3],
        [[1_000_000, 1_033_334], [1_033_334, 1_066_668]],
        True,
        [1_033_334, 1_100_001],
    ]
    assert "同一原片" in result[4]
    assert not posts
