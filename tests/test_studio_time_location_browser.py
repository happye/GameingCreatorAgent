"""Time requests keep original microseconds and never change the ranked search."""

# ruff: noqa: F811

import json

import pytest
from test_studio_crosscut_browser import (  # noqa: F401
    PROJECT,
    RUN_A,
    RUN_B,
    crosscut,
    crosscut_media,
)

expect = pytest.importorskip("playwright.sync_api").expect
pytestmark = pytest.mark.browser


def _search(page):
    with page.expect_response("**/api/inspect?*"):
        page.reload()
    expect(page.locator(".recording > button.row").first).to_be_enabled()
    panel = page.locator(".clip-search")
    panel.get_by_label("搜索方式").select_option("time")
    panel.get_by_label("搜索范围").select_option("all")
    return panel


def _find(panel, query):
    panel.get_by_label("搜索片段", exact=True).fill(query)
    panel.get_by_role("button", name="按时间定位", exact=True).click()


def test_dialogue_search_browses_utterances_and_keeps_exact_source_time(crosscut, crosscut_media):
    page, _, state = crosscut
    _, _, views, _ = crosscut_media
    panel = _search(page)
    view = dict(
        views[RUN_A],
        transcripts=[
            {"text": "别走", "startUs": 5_000_000, "endUs": 5_710_000, "uncertainty": "听不清"},
            {"text": "来了", "startUs": 1_200_000, "endUs": 2_010_000},
            {"text": "坏时间", "startUs": 5_000_000, "endUs": 15_000_000},
        ],
    )
    page.route(
        "**/api/inspect?*",
        lambda route: route.fulfill(json=view if RUN_A in route.request.url else views[RUN_B]),
    )
    page.keyboard.press("Control+k")
    command = page.get_by_label("命令输入")
    command.fill("找对白 别走")
    command.press("Enter")
    expect(panel.get_by_label("搜索方式")).to_have_value("dialogue")
    panel.get_by_role("button", name="查找对白").click()
    group = panel.locator(f'[data-time-run="{RUN_A}"]')
    expect(group).to_contain_text("听不清")
    expect(group.locator(".hit")).to_have_count(1)
    expect(panel.locator(f'[data-time-run="{RUN_B}"]')).to_contain_text("没有可核对的语音转录")
    group.get_by_role("button", name="加入片段篮").click()
    group.get_by_role("button", name="校对这句").click()
    draft = group.get_by_label("校对后的对白")
    expect(draft).to_have_value("别走")
    draft.fill("非法 --> 字幕")
    group.get_by_role("button", name="保存校对").click()
    expect(group.get_by_role("alert")).to_contain_text("有效字幕")
    draft.fill("不要离开")
    group.get_by_role("button", name="保存校对").click()
    expect(page.locator(".basket")).to_contain_text("已校对 · 不要离开")
    checks = page.evaluate(
        """async project => {
            const {clipCorrection} = await import("/assets/studio/dialogue.js");
            const [item] = JSON.parse(localStorage.getItem("studio-basket-v1"))[project];
            const clip = {...item, endUs: 5700000};
            return [clipCorrection(project, clip), clipCorrection("another", clip),
                clipCorrection(project, {...clip, sourceSha256: "e".repeat(64)}),
                clipCorrection(project, {...clip, runId: "b".repeat(32)}),
                clipCorrection(project, {...clip, endUs: 5500000})];
        }""",
        PROJECT,
    )
    assert checks == ["不要离开", "", "", "", ""]
    panel.get_by_label("搜索片段", exact=True).fill("离开")
    panel.get_by_role("button", name="查找对白").click()
    expect(group).to_contain_text("不要离开")
    panel.get_by_label("搜索片段", exact=True).fill("别走")
    panel.get_by_role("button", name="查找对白").click()
    group.get_by_role("button", name="修改校对稿").click()
    expect(group).to_contain_text("识别原文 · 别走")
    group.get_by_role("button", name="恢复识别原文").click()
    expect(page.locator(".basket")).to_contain_text("别走")
    expect(page.locator(".basket")).not_to_contain_text("不要离开")
    panel.get_by_label("搜索片段", exact=True).fill("")
    panel.get_by_role("button", name="浏览全部对白").click()
    expect(group.locator(".hit")).to_have_count(2)
    expect(group.locator(".hit").first).to_contain_text("来了")
    panel.get_by_label("搜索方式").select_option("time")
    expect(panel.locator(".hit")).to_have_count(0)
    page.reload()
    expect(page.get_by_role("button", name="用片段篮直接剪辑")).to_be_enabled()
    saved = page.evaluate("() => JSON.parse(localStorage.getItem('studio-basket-v1'))")[PROJECT]
    assert [(r["origin"], r["startUs"], r["endUs"]) for r in saved] == [
        ("语音转录", 5_000_000, 5_710_000)
    ]
    assert not state["posts"]


def test_exact_head_tail_unmatched_and_persisted_time_range(crosscut):
    page, _, state = crosscut
    panel = _search(page)
    _find(panel, "00:02.125–00:03.750")
    expect(panel.locator(".hit")).to_have_count(2)
    item = panel.locator(f'[data-time-run="{RUN_B}"]')
    item.get_by_role("button", name="加入片段篮").click()
    item.locator(".hit-main").click()
    page.wait_for_function(
        """() => [...document.querySelectorAll('video')].some(v =>
        v.currentSrc.includes('run=' + 'b'.repeat(32)) && v.currentTime >= 2.12)"""
    )
    _find(panel, "片尾2秒")
    expect(item).to_contain_text("11.000–13.000")
    _find(panel, "开头1.75秒")
    expect(item).to_contain_text("0.000–1.750")
    _find(panel, "第15秒")
    expect(panel).to_contain_text("超出可播放画面")
    expect(panel.locator(".hit")).to_have_count(0)
    _find(panel, "00:65")
    expect(panel.get_by_role("alert")).to_contain_text("时间格式")
    _find(panel, "5秒到2秒")
    expect(panel.get_by_role("alert")).to_contain_text("结束时间")
    page.reload()
    expect(page.get_by_role("button", name="用片段篮直接剪辑")).to_be_enabled()
    saved = page.evaluate("() => JSON.parse(localStorage.getItem('studio-basket-v1'))")
    assert [(r["runId"], r["startUs"], r["endUs"]) for r in saved[PROJECT]] == [
        (RUN_B, 2_125_000, 3_750_000)
    ]
    assert not state["posts"]


@pytest.mark.parametrize("crosscut", ["partial"], indirect=True)
def test_relative_time_orders_each_source_and_discloses_missing_windows(crosscut):
    page, _, state = crosscut
    panel = _search(page)
    first = panel.locator(f'[data-time-run="{RUN_A}"]')
    second = panel.locator(f'[data-time-run="{RUN_B}"]')
    _find(panel, "第一次采集前2秒")
    expect(first).to_contain_text("没有匹配")
    expect(second).to_contain_text("0.000–1.000")
    expect(second).to_contain_text("已截到画面边界")
    expect(second).to_contain_text("已核验 2 / 3")
    _find(panel, "最后一次采集后2秒")
    expect(second).to_contain_text("10.500–12.500")
    expect(second).to_contain_text("含未核验窗口")
    expect(panel).to_contain_text("不能证明全片首次或最后一次")
    second.locator("summary").click()
    expect(second).to_contain_text("回看缺口 11.000–12.000")
    _find(panel, "攻击前后1秒")
    expect(first.locator(".hit")).to_have_count(2)
    expect(first).to_contain_text("1.000–3.500")
    first.get_by_role("button", name="核对动作").first.click()
    expect(page.locator(".action-review")).to_be_visible()
    expect(page.locator(".action-review").locator("summary")).to_have_text("多帧动作核对")
    _find(panel, "最后一次不存在的画面")
    expect(panel).to_contain_text("找到 0 段")
    assert not state["posts"]


def _review(page, query):
    form = page.locator(".clip-search")
    form.get_by_label("搜索范围").select_option("current")
    review = form.locator(".time-review")
    expect(form.get_by_label("搜索方式")).to_have_value("time")
    expect(form.get_by_label("搜索范围")).to_have_value("current")
    expect(review).to_be_visible()
    review.locator("summary").click()
    review.get_by_label("时间定位事前参考").fill(query)
    review.get_by_role("button", name="批量对照").click()
    return review


def _report(review):
    with review.page.expect_download() as save:
        review.get_by_role("button", name="下载时间对照报告").click()
    return json.loads(save.value.path().read_text(encoding="utf-8"))


def test_time_reference_draft_reload_isolated_clear_and_conflict(crosscut):
    page, _, state = crosscut
    _search(page)
    text = "首次攻击 | 1-4 | 2-3"
    review = _review(page, text)
    expect(review.get_by_role("region")).to_be_visible()
    form = _search(page)
    form.get_by_label("搜索范围").select_option("current")
    review.locator("summary").click()
    field = review.get_by_label("时间定位事前参考")
    expect(field).to_have_value(text)
    expect(review).to_contain_text("已恢复本机")
    expect(review.get_by_role("region")).to_have_count(0)
    page.locator(".recording > button.row").filter(has_text="采集录像").click()
    expect(field).to_have_value("")
    page.locator(".recording > button.row").filter(has_text="攻击录像").click()
    expect(field).to_have_value(text)
    review.locator("summary").click()
    key = page.evaluate("Object.keys(localStorage).find(k=>k.startsWith('studio-time-refs-v1:'))")
    page.evaluate("k=>localStorage.setItem(k, '另一页的参考')", key)
    field.fill("片头2秒|0-2")
    expect(review).to_contain_text("本页未覆盖")
    assert page.evaluate("k=>localStorage.getItem(k)", key) == "另一页的参考"
    page.evaluate("([k,v])=>localStorage.setItem(k,v)", [key, text])
    page.once("dialog", lambda dialog: dialog.dismiss())
    review.get_by_role("button", name="清空参考").click()
    expect(field).to_have_value("片头2秒|0-2")
    page.once("dialog", lambda dialog: dialog.accept())
    review.get_by_role("button", name="清空参考").click()
    expect(field).to_have_value("")
    assert page.evaluate("k=>localStorage.getItem(k)", key) is None
    assert not state["posts"]


@pytest.mark.parametrize("crosscut", ["partial"], indirect=True)
def test_time_search_uses_selected_partial_version_over_complete(crosscut, crosscut_media):
    page, _, state = crosscut
    _, (first, second), views, _ = crosscut_media
    variant = "c" * 32
    partial = dict(
        second,
        status="failed",
        errorCode="analysis.coverage_gap",
        completedEligible=False,
        preparedPreview=True,
        videoUrl=views[RUN_B]["media"]["videoUrl"],
    )
    runs = [first, dict(second, id=variant), partial]
    page.route("**/api/runs?*", lambda route: route.fulfill(json={"runs": runs}))
    panel = _search(page)
    _find(panel, "11-12")
    expect(panel.locator(f'[data-time-run="{variant}"]')).to_have_count(1)
    page.locator(".recording details summary").click()
    page.locator(f'[data-analysis-run="{RUN_B}"]').click()
    expect(panel).to_contain_text("已切换分析版本")
    _find(panel, "11-12")
    hit = panel.locator(f'[data-time-run="{RUN_B}"]')
    expect(hit).to_contain_text("含未核验窗口")
    expect(hit).to_contain_text("版本 bbbbbbbb")
    expect(panel.locator(f'[data-time-run="{variant}"]')).to_have_count(0)
    expect(panel).not_to_contain_text("已切换分析版本")
    assert not state["posts"]


def test_unanalysed_video_keeps_absolute_review_beside_missing_actions(crosscut, crosscut_media):
    page, _, state = crosscut
    _, (first, second), views, _ = crosscut_media
    raw = dict(
        second,
        status="prepared",
        completedEligible=False,
        preparedPreview=True,
        videoUrl=views[RUN_B]["media"]["videoUrl"],
    )
    page.route("**/api/runs?*", lambda route: route.fulfill(json={"runs": [first, raw]}))
    _search(page)
    page.locator(".recording > button.row").filter(has_text="采集录像").click()
    review = _review(page, "首次攻击 | 无\n片头2秒 | 0-2")
    data = _report(review)
    assert data["summary"]["unscored"] == 2
    assert data["rows"][0]["hits"] == []
    assert data["rows"][1]["hits"][0]["endUs"] == 2_000_000
    assert data["summary"]["falsePositive"]["total"] == 0
    assert not state["posts"]


def test_time_review_measures_actual_candidates_and_separates_missing_evidence(crosscut):
    page, _, state = crosscut
    _search(page)
    page.locator(".recording > button.row").filter(has_text="攻击录像").click()
    review = _review(
        page,
        "攻击前后1秒 | 1-3.5,8-10.5,11-12\n首次攻击前1秒\t1-2\t2-2.5\n"
        "最后一次攻击后1秒|9.5-10.5|2-2.5\n首次采集|无\n首次举盾|无\n"
        "首次语音「攻击」|无\n2-4|2-5\n6-7|1-2",
    )
    data = _report(review)
    assert data["runId"] == RUN_A and data["project"] == PROJECT
    assert data["purpose"] == "development" and data["sourceSha256"]
    m = data["summary"]
    assert m["hit5"] == m["hit10"] == {"count": 4, "total": 5}
    assert m["hit10Strict"] == {"count": 3, "total": 5}
    assert m["orderCorrect"] == m["falsePositive"] == {"count": 1, "total": 2}
    assert m["evidenceRecall10"] == {"count": 2, "total": 3}
    assert m["unscored"] == 1 and data["rows"][5]["metrics"] is None
    assert data["rows"][0]["metrics"]["evidenceRanks"] == [1, 2, None]
    assert data["rows"][0]["hits"][1]["anchor"]["startUs"] == 9_000_000
    review.get_by_role("button", name="参考 8–10.5 秒").click()
    page.wait_for_function(
        "() => [...document.querySelectorAll('video')].some(v=>v.currentTime>=8)"
    )
    review.get_by_label("查看对照查询").select_option("2")
    expect(review.get_by_role("region")).to_contain_text("事件顺序不符")
    review.get_by_label("时间定位事前参考").fill("首次攻击|1-3\n首次攻击|2-1")
    review.get_by_role("button", name="批量对照").click()
    expect(review.get_by_role("alert")).to_contain_text("第 2 行")
    expect(review.get_by_role("region")).to_have_count(0)
    page.locator(".recording > button.row").filter(has_text="采集录像").click()
    expect(page.get_by_label("时间定位事前参考")).to_have_value("")
    assert not state["posts"]


@pytest.mark.parametrize("crosscut", ["partial"], indirect=True)
def test_time_review_gaps_are_not_true_negatives(crosscut):
    page, _, state = crosscut
    _search(page)
    page.locator(".recording > button.row").filter(has_text="采集录像").click()
    review = _review(page, "首次攻击 | 无\n最后一次采集后2秒 | 10.5–12.5 | 10-10.5")
    report = _report(review)
    assert report["runId"] == RUN_B and report["gaps"][0]["startUs"] == 11_000_000
    assert report["summary"]["falsePositive"] == {"count": 0, "total": 0}
    assert report["summary"]["unscored"] == 2
    assert report["rows"][1]["hits"][0]["gap"]
    assert not state["posts"]


def test_time_review_uses_first_ten_distinct_matches(crosscut):
    page, _, _ = crosscut
    outcome = page.evaluate("""async () => {
        const {compareTime} = await import("/assets/studio/time-review.js");
        const ref = (startUs, endUs) => ({startUs, endUs});
        const hits = Array(5).fill(ref(0,1)).concat([ref(4,6),ref(4,5)],
            Array(3).fill(ref(0,1)),[ref(7,8)]);
        return compareTime({refs:[ref(4,5),ref(5,6),ref(7,8)]}, {hits}).metrics;
    }""")
    assert outcome["hit5"] is False and outcome["hit10"] is True
    assert outcome["evidenceRanks"] == [7, 6, None]


def test_time_and_crosscut_evidence_require_one_affirmed_occurrence(crosscut):
    page, _, state = crosscut
    observed = page.evaluate("""async () => {
        const {supportedFact} = await import("/assets/studio/time-location.js");
        const hit = (term, ...displayFacts) => supportedFact({displayFacts, mechanicTags:[term]}, term);
        return [hit("技能", "未能释放技能"), hit("联机", "“双人联机”尚未开放"),
            hit("击杀", "战斗、击杀与联机均为零次"), hit("击杀", "预告片展示击杀"),
            hit("联机", "联机将在下一版开放"), hit("技能", "未释放技能", "成功释放技能"),
            hit("击杀", "没有对话但完成 １０ 次击杀"), hit("3v3", "13v3", "开放３Ｖ３"),
            hit("联机", "未开放联机，更新后实测双人联机"),
            hit("联机", "联机模式仅预告"), hit("联机", "联机仅为预告"),
            hit("联机", "多人联机暂不开放"), hit("击杀", "无伤击杀首领"),
            hit("通关", "无伤通关"), hit("击杀", "没有无伤击杀")];
    }""")
    assert observed == [
        None,
        None,
        None,
        None,
        None,
        "成功释放技能",
        "没有对话但完成 １０ 次击杀",
        "开放３Ｖ３",
        "未开放联机，更新后实测双人联机",
        None,
        None,
        None,
        "无伤击杀首领",
        "无伤通关",
        None,
    ]
    assert not state["posts"]
