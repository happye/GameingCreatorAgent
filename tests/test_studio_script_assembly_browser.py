"""Whole-recording goals only: no timeline writes by the test harness."""

import asyncio
import json
import shutil

import pytest
from f_mixed_sources import FFMPEG, FFPROBE, http_json, wait_job
from test_inspection_http import workspace
from test_narration_jobs import engine as engine
from test_studio_music_sketches_browser import timed_tone
from test_studio_pair_match_browser import seed
from test_studio_script_first_browser import (
    MANUAL_PLAN,
    NARRATIONS,
    _lock_script,
    playwright,
)
from test_studio_script_first_browser import crosscut_media as crosscut_media
from test_studio_script_first_browser import script_first as script_first

pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
expect = playwright.expect
SCRIPT = "《red》来啦。继续加油。《blue》再见。"


def open_assembly(dialog, seconds):
    dialog.get_by_text("整片自动粗剪（非语义）", exact=True).click()
    box = dialog.locator(".script-assembly")
    box.get_by_role("button", name="选用全部原片").click()
    box.get_by_label("自动粗剪总秒数").fill(str(seconds))
    return box


def check_history(page, base, revision, saved):
    parent = revision.value.request.post_data_json["parentJobId"]
    state = http_json(base, "/api/creation/jobs/" + parent)
    plan = state["plans"][0]
    assert state["sourceMode"] == "manual" and state["brief"]["targetDuration"] == 3
    origin = plan["scriptOrigin"]
    assert origin["verification"] == "registered-intervals-and-narration-clock-v1"
    assert origin["methods"] == ["filename"] * 4
    assert (origin["tailFrames"], origin["outputFrames"]) == (24, 90)
    assert (
        origin["narrationAssetJobId"]
        == revision.value.request.post_data_json["narration"]["assetJobId"]
    )
    page.goto(f"{base}/studio?project=artifacts%2Fproject&job={saved}")
    page.get_by_role("tab", name="剪辑", exact=True).click()
    page.get_by_text("首版取景记录 · 按稿自动粗剪", exact=True).click()
    expect(page.get_by_text("工作台申报：", exact=False)).to_contain_text("文件名线索 4 镜")
    expect(page.get_by_text("服务端核对原片区间", exact=False)).to_contain_text("未复算取景算法")


def test_entire_script_with_generated_score_and_automatic_tail(tmp_path, monkeypatch, engine):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    timed_tone(engine, monkeypatch)
    tools = tmp_path / ".tools/ffmpeg/bin"
    tools.mkdir(parents=True)
    for tool in (FFMPEG, FFPROBE):
        try:
            (tools / tool.name).hardlink_to(tool)
        except OSError:
            shutil.copy2(tool, tools / tool.name)
    asyncio.run(seed(tmp_path))
    with workspace(tmp_path) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_default_timeout(10000)
            page.goto(f"{base}/studio?project=artifacts%2Fproject")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            page.get_by_role("button", name="按稿找画面", exact=True).click()
            dialog = page.get_by_role("dialog", name="按稿找画面", exact=True)
            dialog.get_by_label("定稿正文").fill(SCRIPT)
            dialog.get_by_role("button", name="锁定稿件并找画面").click()
            box = open_assembly(dialog, 3)
            box.get_by_label("使用本机试音配乐").check()
            box.get_by_role("button", name="预览自动粗剪").click()
            review = box.get_by_role("region", name="整片粗剪预览")
            expect(review).to_contain_text("4 镜 · 3 秒 · 已有证据 0 镜")
            expect(review.locator("li")).to_contain_text(
                ["red.mp4", "red.mp4", "blue.mp4", "blue.mp4"]
            )
            review.get_by_role("button", name="试听项目配乐").click()
            expect(review.get_by_role("button", name="停止试听")).to_be_visible()
            assert not http_json(base, "/api/creation/music")["tracks"]
            with page.expect_response("**/api/creation/revisions") as revision:
                review.get_by_role("button", name="采用自动粗剪并生成首版").click()
            saved = revision.value.json()["jobId"]
            expect(dialog).not_to_be_visible(timeout=20000)
            check_history(page, base, revision, saved)
            page.get_by_role("tab", name="导出", exact=True).click()
            page.locator(".subtitle-choice").select_option("sidecar")
            with page.expect_response("**/api/creation/renders") as response:
                page.locator(".export-movie").click()
            assert response.value.request.post_data_json["revisionJobId"] == saved
            job = response.value.json()["jobId"]
            state = wait_job(base, job, 60)
            assert state["status"] == "completed", state.get("error")
            result = tmp_path / ".cache/workspace/creations/jobs" / job / "result"
            receipt = json.loads((result / "receipt.json").read_bytes())
            assert receipt["frames"] == 90
            assert receipt["audioMix"]["sourceGainDb"] == -18
            assert receipt["audioMix"]["bgm"]["gainDb"] == -12
            assert receipt["music"]["licenseStatus"] == "unknown"
            assert receipt["narration"]["selection"]["startFrame"] == 0
            assert (result / "narration.txt").read_text("utf-8") == SCRIPT
            assert (result / "subtitles.srt").read_text("utf-8").count("-->") == 3
            assert engine.synthesized == 1
        finally:
            browser.close()


@pytest.mark.parametrize("script_first", ["prepared"], indirect=True)
def test_no_partial_cut_and_no_writes_when_a_source_changes(script_first):
    page, runs, posts, _ = script_first
    dialog = _lock_script(page)
    box = open_assembly(dialog, 2)
    preview = box.get_by_role("button", name="预览自动粗剪")
    preview.click()
    expect(dialog).to_contain_text("目标短于原旁白")
    box.get_by_label("自动粗剪总秒数").fill("80")
    preview.click()
    expect(dialog).to_contain_text("没有足够的连续空闲画面")
    box.get_by_label("自动粗剪总秒数").fill("6")
    box.get_by_label("使用本机试音配乐").check()
    preview.click()
    confirm = box.get_by_role("button", name="采用自动粗剪并生成首版")
    expect(confirm).to_be_enabled()
    runs[0]["sourceName"] = "different.mp4"
    confirm.click()
    expect(dialog).to_contain_text("整片来源或时钟已变化")
    assert [path for path, _ in posts] == [NARRATIONS]


def test_whole_recording_cut_keeps_verified_matches(script_first):
    page, runs, posts, _ = script_first
    dialog = _lock_script(page)
    box = open_assembly(dialog, 6)
    box.get_by_role("button", name="预览自动粗剪").click()
    expect(box).to_contain_text("已有证据 2 镜")
    box.get_by_role("button", name="采用自动粗剪并生成首版").click()
    expect(dialog).to_contain_text("测试模拟首版保存失败")
    assert [path for path, _ in posts] == [NARRATIONS, MANUAL_PLAN]
    assert [clip["runId"] for clip in posts[-1][1]["clips"][:2]] == [r["id"] for r in runs]


@pytest.mark.parametrize("script_first", ["prepared"], indirect=True)
def test_chapter_mapping_is_not_substring_or_selection_order(script_first):
    page, runs, posts, _ = script_first
    result = page.evaluate(
        """async runs => {
            const {assemblyRows} = await import("/assets/studio/script_assembly.js");
            const choose = (files, labels, complete = true) => {
                const selected = runs.map((r,i) => ({...r,sourceName:files[i]}));
                const rows = labels.map((name,i) => ({
                    text:'《' + name + '》。', frames:30, startFrame:i*30, choice:null, keyword:'',
                }));
                try {
                    return assemblyRows(rows, selected, 2, 30, complete).map(r =>
                        [r.choice.name, r.choice.inferred]);
                } catch (error) { return error.message; }
            };
            return [
                choose(["游侠2.mp4", "游侠.mp4"], ["游侠", "游侠2"]),
                choose(["游侠2.mp4", "游侠与游侠2.mp4"], ["游侠", "游侠2"]),
                choose(["28城.mp4", "Dawn.mp4"], ["二十八城", "日出"]),
                choose(["28城.mp4", "Dawn.mp4"], ["二十八城", "日出"], false),
                choose(["通关.mp4", "营地.mp4"], ["风帆", "雪山"]),
            ];
        }""",
        runs,
    )
    assert result[0] == [["游侠.mp4", False], ["游侠2.mp4", False]]
    assert "包含多个章节名" in result[1]
    assert result[2] == [["28城.mp4", False], ["Dawn.mp4", True]]
    assert all("没有明确对应的原片" in message for message in result[3:])
    assert not posts
