"""A cross-recording rough cut uses saved evidence and waits for user confirmation."""

import json
import subprocess
from copy import deepcopy
from urllib.parse import parse_qs, urlencode, urlsplit

import pytest
from test_benchmark_source_clock_browser import FFMPEG
from test_inspection_http import workspace
from test_preview_clock_align_browser import _seed_from_file

from gamingcreator.application.browser_source_clock import build_source_clock, clock_document

playwright = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser

PROJECT = "artifacts/project"
RUN_A = "a" * 32
RUN_B = "b" * 32
REQUEST = "把攻击和采集交叉剪辑，第二段短2秒"
MANUAL_PLAN = "/api/creation/manual-plans"


def _ffmpeg(*args):
    subprocess.run(
        [str(FFMPEG), "-v", "error", "-nostdin", *map(str, args)],
        check=True,
        capture_output=True,
        timeout=20,
    )


def _recording(root, run_id, source_name, color, events):
    video = root / source_name
    _ffmpeg(
        "-f",
        "lavfi",
        "-i",
        f"color=c={color}:s=64x48:r=20:d=13",
        "-c:v",
        "libx264",
        "-movflags",
        "+faststart",
        video,
    )
    _, bundle, _ = _seed_from_file(root, video, run_id=run_id, source_name=source_name)
    asset = bundle.asset
    clock = clock_document(build_source_clock(asset))
    identity = {"project": PROJECT, "run": run_id}
    run = {
        "id": run_id,
        "sourceName": source_name,
        "mediaId": asset.media_id,
        "sourceSha256": asset.sha256,
        "durationUs": asset.duration_us,
        "sourceClock": clock,
        "status": "completed",
        "completedEligible": True,
    }
    view = {
        "runId": run_id,
        "media": {
            "id": asset.media_id,
            "name": source_name,
            "sha256": asset.sha256,
            "durationUs": asset.duration_us,
            "sourceClock": clock,
            "videoUrl": "/api/media?" + urlencode(identity),
        },
        "timeline": [],
        "evidence": [],
    }
    for index, (start_us, fact) in enumerate(events):
        event_id = f"{run_id}:{asset.media_id}:event:{index:06d}"
        evidence_id = f"{run_id}:{asset.media_id}:image:{index:06d}"
        view["timeline"].append(
            {
                "eventId": event_id,
                "startUs": start_us,
                "endUs": start_us + 500_000,
                "displayFacts": [fact],
                "mechanicTags": [],
                "evidenceIds": [evidence_id],
            }
        )
        view["evidence"].append(
            {
                "id": evidence_id,
                "kind": "image",
                "startUs": start_us + 250_000,
                "endUs": start_us + 250_000,
                "url": "/api/evidence?" + urlencode({**identity, "id": evidence_id}),
            }
        )
    return run, view


@pytest.fixture(scope="module")
def crosscut_media(tmp_path_factory):
    root = tmp_path_factory.mktemp("crosscut-recordings")
    first = _recording(
        root,
        RUN_A,
        "攻击录像.mp4",
        "red",
        [
            (2_000_000, "角色挥剑攻击敌人"),
            (9_000_000, "角色举盾反击并攻击敌人"),
        ],
    )
    second = _recording(
        root,
        RUN_B,
        "采集录像.mp4",
        "blue",
        [
            (5_000_000, "角色蹲下采集矿石"),
            (5_250_000, "角色继续采集矿石"),
            (7_000_000, "角色采集草药"),
            (10_000_000, "角色采集木材"),
            (1_000_000, "角色采集果实"),
        ],
    )
    image = root / "evidence.png"
    _ffmpeg("-i", root / first[0]["sourceName"], "-frames:v", "1", image)
    return root, (first[0], second[0]), {RUN_A: first[1], RUN_B: second[1]}, image.read_bytes()


@pytest.fixture
def crosscut(crosscut_media, request):
    root, runs, views, image = crosscut_media
    views = deepcopy(views)
    partial = getattr(request, "param", "") == "partial"
    if partial:
        runs = (
            runs[0],
            dict(
                runs[1],
                status="failed",
                errorCode="analysis.coverage_gap",
                preparedPreview=True,
                completedEligible=False,
                videoUrl=views[RUN_B]["media"]["videoUrl"],
            ),
        )
    state = {
        "delay_b": False,
        "hide_evidence_b": False,
        "posts": [],
        "inspects": [],
        "delayed": [],
        "second": views[RUN_B],
    }

    def answer(route):
        request = route.request
        url = urlsplit(request.url)
        params = parse_qs(url.query)
        if request.method == "POST":
            state["posts"].append(url.path)
            route.fulfill(status=409, json={"message": "测试仅核对剪辑请求"})
        elif url.path == "/api/runs":
            route.fulfill(json={"runs": runs})
        elif url.path == "/api/inspect":
            run = params["run"][0]
            state["inspects"].append(run)
            view = views[run]
            if run == RUN_B:
                missing_frames = {7_250_000}
                if state.get("missing_latest"):
                    missing_frames.add(10_250_000)
                view = dict(
                    view,
                    evidence=[
                        row for row in view["evidence"] if row["startUs"] not in missing_frames
                    ],
                )
            if run == RUN_B and partial:
                assert params["partial"] == ["1"]
                view = dict(
                    view,
                    partialCoverage={"verifiedWindows": 2, "plannedWindows": 3},
                    unverifiedWindows=[
                        {"stageId": "vision-000002", "startUs": 11_000_000, "endUs": 12_000_001}
                    ],
                )
            if run == RUN_B and state["delay_b"]:
                state["delayed"].append((route, view))
            else:
                if run == RUN_B and state["hide_evidence_b"]:
                    view = {**view, "evidence": []}
                route.fulfill(json=view)
        elif url.path == "/api/evidence":
            assert params["project"] == [PROJECT]
            run = params["run"][0]
            assert params["id"][0] in {item["id"] for item in views[run]["evidence"]}
            index = int(params["id"][0].rsplit(":", 1)[1])
            if run == RUN_B and index in state.get("broken", ()):
                state.setdefault("attempted", []).append(index)
                route.fulfill(body=b"not an image", content_type="image/png")
            else:
                route.fulfill(body=image, content_type="image/png")
        else:
            route.continue_()

    with workspace(root) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            page.route("**/api/**", answer)
            with page.expect_response("**/api/inspect?*"):
                page.goto(f"{base}/studio")
            dialog = _open_crosscut(page)
            dialog.get_by_label("录像 A").select_option(RUN_A)
            dialog.get_by_label("录像 B").select_option(RUN_B)
            yield page, dialog, state
        finally:
            browser.close()


def _open_crosscut(page):
    page.get_by_role("button", name="跨录像试剪", exact=True).click()
    return page.get_by_role("dialog", name="跨录像试剪")


def _request_crosscut(dialog, text=REQUEST):
    dialog.get_by_label("交叉剪辑需求").fill(text)
    dialog.get_by_role("button", name="查找并试剪", exact=True).click()


def _confirm(dialog):
    return dialog.get_by_role("button", name="选用并打开剪辑", exact=True)


def test_crosscut_previews_evidence_and_posts_ordered_trimmed_clips_after_confirmation(crosscut):
    page, dialog, state = crosscut
    _request_crosscut(dialog)
    shots = dialog.locator("li[data-crosscut-shot]")
    playwright.expect(shots).to_have_count(3)
    for index, fact in enumerate(("攻击敌人", "采集矿石", "反击并攻击敌人")):
        playwright.expect(shots.nth(index)).to_contain_text(fact)
    page.wait_for_function("""() => {
        const images = [...document.querySelectorAll('li[data-crosscut-shot] img')];
        return images.length === 3 && images.every(image => image.complete && image.naturalWidth);
    }""")
    assert state["posts"] == []

    reviewed = []
    bounds = page.get_by_label("预览窗").get_by_label("预览进度")
    for index, (name, start, end) in enumerate(
        (("攻击录像", 750_000, 3_750_000), ("采集录像", 4_750_000, 5_750_000)), 1
    ):
        dialog.get_by_role("button", name=f"回看第 {index} 镜", exact=True).click()
        playwright.expect(dialog).to_be_hidden()
        playwright.expect(
            page.locator(".recording button.row").filter(has_text=name)
        ).to_have_attribute("aria-current", "true")
        playwright.expect(bounds).to_have_attribute("min", str(start))
        playwright.expect(bounds).to_have_attribute("max", str(end))
        reviewed.append((int(bounds.get_attribute("min")), int(bounds.get_attribute("max"))))
        _open_crosscut(page)
    assert state["posts"] == []

    with page.expect_response(f"**{MANUAL_PLAN}") as saved:
        _confirm(dialog).click()
    assert saved.value.status == 409
    assert state["posts"] == [MANUAL_PLAN]
    payload = saved.value.request.post_data_json
    clips = payload["clips"]
    assert payload["projectId"] == PROJECT
    assert [clip["runId"] for clip in clips] == [RUN_A, RUN_B, RUN_A]
    assert len({clip["sourceSha256"] for clip in clips}) == 2
    for clip, event_start, duration in zip(
        clips, (2_000_000, 5_000_000, 9_000_000), (3_000_000, 1_000_000, 3_000_000), strict=True
    ):
        assert clip["endUs"] - clip["startUs"] == duration
        assert clip["startUs"] <= event_start < event_start + 500_000 <= clip["endUs"]
    assert [(clip["startUs"], clip["endUs"]) for clip in clips[:2]] == reviewed


def test_crosscut_blocks_unsupported_directions_and_cuts_without_evidence(crosscut):
    _, dialog, state = crosscut
    _request_crosscut(dialog, "保留开头旁白，把失败和最后一次成功交叉剪在一起，第二段短两秒")
    playwright.expect(dialog.get_by_role("status")).to_contain_text("旁白")
    playwright.expect(dialog.locator("li[data-crosscut-shot]")).to_have_count(0)
    playwright.expect(_confirm(dialog)).to_be_disabled()
    assert state["posts"] == []

    state["hide_evidence_b"] = True
    _request_crosscut(dialog)
    playwright.expect(dialog.get_by_role("status")).to_contain_text("缺少")
    playwright.expect(dialog.locator("li[data-crosscut-shot]")).to_have_count(1)
    playwright.expect(dialog.locator("li[data-crosscut-shot]")).to_contain_text("攻击敌人")
    playwright.expect(_confirm(dialog)).to_be_disabled()
    assert state["posts"] == []


def test_failed_frame_waits_for_explicit_next_candidate_and_new_consent(crosscut):
    page, dialog, state = crosscut
    state["broken"] = {0}
    _request_crosscut(dialog)
    retry = dialog.get_by_role("button", name="换下一候选再核对")
    playwright.expect(retry).to_be_visible()
    playwright.expect(dialog.locator("[data-crosscut-shot]")).to_have_count(1)
    playwright.expect(_confirm(dialog)).to_be_disabled()
    assert state["attempted"] == [0] and not state["posts"]
    retry.click()
    playwright.expect(dialog.locator("[data-crosscut-shot]")).to_have_count(3)
    playwright.expect(dialog.locator("[data-crosscut-shot='2']")).to_contain_text("继续采集矿石")
    playwright.expect(dialog.get_by_label("未通过的采样帧")).to_contain_text("5.250 秒")
    playwright.expect(_confirm(dialog)).to_be_disabled()
    dialog.get_by_role("checkbox", name="已核对跳过坏帧后的替代镜头").check()
    playwright.expect(_confirm(dialog)).to_be_enabled()
    assert state["attempted"] == [0] and state["posts"] == []
    with page.expect_response(f"**{MANUAL_PLAN}") as saved:
        _confirm(dialog).click()
    assert state["posts"] == [MANUAL_PLAN]
    assert saved.value.request.post_data_json["clips"][1]["startUs"] == 5_000_000


def test_failed_frames_stop_at_limit_and_cannot_bypass_explicit_order(crosscut):
    _, dialog, state = crosscut
    state["broken"] = {0, 1, 3, 4}
    retry = dialog.get_by_role("button", name="换下一候选再核对")
    _request_crosscut(dialog)
    retry.click()
    retry.click()
    playwright.expect(dialog.get_by_role("status")).to_contain_text("已达 3 次核对上限")
    playwright.expect(retry).to_have_count(0)
    assert state["attempted"] == [0, 1, 3]
    for word, expected in (("首次", 4), ("最后一次", 3)):
        _request_crosscut(dialog, REQUEST.replace("采集", word + "采集"))
        playwright.expect(dialog.get_by_role("status")).to_contain_text("不会另换时序")
        playwright.expect(retry).to_have_count(0)
        playwright.expect(_confirm(dialog)).to_be_disabled()
        assert state["attempted"][-1] == expected
    assert state["attempted"] == [0, 1, 3, 4, 3]
    assert not state["posts"]


def test_changing_request_discards_paused_crosscut(crosscut):
    _, dialog, state = crosscut
    state["broken"] = {0}
    _request_crosscut(dialog)
    retry = dialog.get_by_role("button", name="换下一候选再核对")
    playwright.expect(retry).to_be_visible()
    dialog.get_by_label("交叉剪辑需求").fill("把攻击和木材交叉剪辑")
    playwright.expect(retry).to_have_count(0)
    playwright.expect(dialog.locator("[data-crosscut-shot]")).to_have_count(0)
    playwright.expect(dialog.get_by_label("未通过的采样帧")).to_have_count(0)
    assert not state["posts"]


def test_crosscut_swaps_and_undoes_only_the_second_shot_until_confirmation(crosscut):
    page, dialog, state = crosscut
    _request_crosscut(dialog)
    shots = dialog.locator("li[data-crosscut-shot]")
    middle = shots.nth(1)
    swap = dialog.get_by_role("button", name="换一个第二镜", exact=True)
    undo = dialog.get_by_role("button", name="撤销换镜", exact=True)
    playwright.expect(swap).to_be_enabled()
    playwright.expect(shots).to_have_count(3)
    playwright.expect(middle).to_contain_text("角色蹲下采集矿石")
    originals = shots.all_text_contents()
    original_images = [shot.locator("img").get_attribute("src") for shot in shots.all()]
    inspects = state["inspects"].copy()
    assert RUN_A in inspects and RUN_B in inspects

    swap.click()
    playwright.expect(undo).to_be_enabled()
    if "木材" in middle.inner_text():
        start, end, frame = 9_750_000, 10_750_000, "10.250"
    else:
        playwright.expect(middle).to_contain_text("果实")
        start, end, frame = 750_000, 1_750_000, "1.250"
    image = middle.get_by_role("img", name=f"{frame} 秒采样帧")
    playwright.expect(image).to_have_js_property("naturalWidth", 64)
    assert image.get_attribute("src") != original_images[1]
    replacement = middle.text_content()
    playwright.expect(shots).to_have_text([originals[0], replacement, originals[2]])
    playwright.expect(shots.first.locator("img")).to_have_attribute("src", original_images[0])
    playwright.expect(shots.last.locator("img")).to_have_attribute("src", original_images[2])
    assert state["inspects"] == inspects
    assert not state["posts"]

    undo.click()
    playwright.expect(swap).to_be_enabled()
    playwright.expect(shots).to_have_text(originals)
    playwright.expect(middle.locator("img")).to_have_attribute("src", original_images[1])
    assert state["inspects"] == inspects
    assert not state["posts"]

    swap.click()
    playwright.expect(middle).to_have_text(replacement)
    assert state["inspects"] == inspects
    assert not state["posts"]
    with page.expect_response(f"**{MANUAL_PLAN}") as saved:
        _confirm(dialog).click()
    assert state["posts"] == [MANUAL_PLAN]
    clips = saved.value.request.post_data_json["clips"]
    assert [(clip["runId"], clip["startUs"], clip["endUs"]) for clip in clips] == [
        (RUN_A, 750_000, 3_750_000),
        (RUN_B, start, end),
        (RUN_A, 7_750_000, 10_750_000),
    ]


def test_crosscut_stops_a_pending_read_and_ignores_its_late_result(crosscut):
    page, dialog, state = crosscut
    state["delay_b"] = True

    def inspecting_b(request):
        url = urlsplit(request.url)
        return url.path == "/api/inspect" and parse_qs(url.query).get("run") == [RUN_B]

    with page.expect_request(inspecting_b):
        _request_crosscut(dialog)
    with page.expect_event("requestfailed", predicate=inspecting_b):
        dialog.get_by_role("button", name="停止查找", exact=True).click()
    [(route, view)] = state["delayed"]
    try:
        route.fulfill(json=view)
    except playwright.Error:
        # The browser may have already closed the cancelled request.
        pass
    playwright.expect(dialog.get_by_role("status")).to_contain_text("已停止查找")
    playwright.expect(dialog.locator("li[data-crosscut-shot]")).to_have_count(1)
    playwright.expect(dialog.locator("li[data-crosscut-shot]")).to_contain_text("攻击敌人")
    playwright.expect(_confirm(dialog)).to_be_disabled()
    assert state["posts"] == []


def test_crosscut_orders_by_source_time_and_never_skips_missing_latest(crosscut):
    page, dialog, state = crosscut
    second = dialog.locator("li[data-crosscut-shot]").nth(1)
    for phrase, fact in [("首次", "果实"), ("最后一次", "木材")]:
        _request_crosscut(dialog, f"把攻击和{phrase}采集交叉剪在一起，第二段短两秒")
        playwright.expect(second).to_contain_text(fact)
        consent = dialog.get_by_role("checkbox", name="仅采用已有证据中的候选")
        playwright.expect(consent).not_to_be_checked()
        playwright.expect(_confirm(dialog)).to_be_disabled()
        consent.check()
        playwright.expect(_confirm(dialog)).to_be_enabled()
        playwright.expect(
            dialog.get_by_role("button", name="换一个第二镜", exact=True)
        ).to_be_hidden()
    assert not state["posts"]
    state["missing_latest"] = True
    _request_crosscut(dialog, "把攻击和最后一次采集交叉剪辑")
    playwright.expect(dialog.get_by_role("status")).to_contain_text("最晚匹配缺少")
    playwright.expect(second).to_have_count(0)
    playwright.expect(_confirm(dialog)).to_be_disabled()
    assert not state["posts"]


@pytest.mark.parametrize("crosscut", ["partial"], indirect=True)
def test_crosscut_partial_windows_are_reviewable_and_require_consent(crosscut):
    page, dialog, state = crosscut
    _request_crosscut(dialog, "把攻击和最后一次采集交叉剪辑，第二段短2秒")
    dialog.get_by_text("已核验 2 / 3 窗口", exact=False).click()
    playwright.expect(dialog.locator("li[data-crosscut-shot]")).to_have_count(3)
    playwright.expect(_confirm(dialog)).to_be_disabled()
    bounds = page.get_by_label("预览窗").get_by_label("预览进度")
    for name, start, end in [
        ("回看缺口", 10_000_000, 13_000_000),
        ("回看第 2 镜", 9_750_000, 10_750_000),
    ]:
        dialog.get_by_role("button", name=name).click()
        playwright.expect(bounds).to_have_attribute("min", str(start))
        playwright.expect(bounds).to_have_attribute("max", str(end))
        if name == "回看缺口":
            search = page.locator(".clip-search")
            search.get_by_text("已核验 2 / 3 窗口", exact=False).click()
            playwright.expect(search.get_by_role("button", name="回看缺口")).to_be_visible()
        _open_crosscut(page)
    assert not state["posts"]
    dialog.get_by_role("checkbox", name="仅采用已有证据中的候选").check()
    with page.expect_response(f"**{MANUAL_PLAN}") as accepted:
        _confirm(dialog).click()
    clip = accepted.value.request.post_data_json["clips"][1]
    assert clip["runId"] == RUN_B and clip["startUs"] == 9_750_000 and clip["endUs"] == 10_750_000


@pytest.mark.parametrize("crosscut", ["partial"], indirect=True)
def test_crosscut_change_requires_fresh_consent_for_partial_analysis(crosscut):
    _, dialog, state = crosscut
    _request_crosscut(dialog)
    consent = dialog.get_by_role("checkbox", name="仅采用已有证据中的候选")
    for label in ("换一个第二镜", "撤销换镜"):
        consent.check()
        playwright.expect(_confirm(dialog)).to_be_enabled()
        dialog.get_by_role("button", name=label, exact=True).click()
        playwright.expect(consent).not_to_be_checked()
        playwright.expect(_confirm(dialog)).to_be_disabled()
    assert not state["posts"]


def _restore_crosscut(page):
    page.reload()
    dialog = _open_crosscut(page)
    restore = dialog.get_by_role("button", name="恢复并重新核对")
    playwright.expect(restore).to_be_visible()
    playwright.expect(dialog.locator("[data-crosscut-shot]")).to_have_count(0)
    playwright.expect(_confirm(dialog)).to_be_disabled()
    restore.click()
    return dialog


def _crosscut_draft(page):
    return page.evaluate("""() => {
        const key = Object.keys(localStorage).find(k => k.startsWith('studio-crosscut-v1:'));
        return [key, localStorage.getItem(key)];
    }""")


def test_crosscut_reopens_exact_replacement_with_no_automatic_consent_or_writes(crosscut):
    page, dialog, state = crosscut
    _request_crosscut(dialog)
    dialog.get_by_role("button", name="换一个第二镜").click()
    second = dialog.locator("[data-crosscut-shot='2']")
    playwright.expect(second).to_contain_text("木材")
    original = dialog.locator(
        "[data-crosscut-shot] strong, [data-crosscut-shot] p"
    ).all_text_contents()
    _, raw = _crosscut_draft(page)
    assert REQUEST in raw
    assert all(term not in raw for term in ("/api/", "木材", "accepted", "攻击录像.mp4"))
    state["inspects"].clear()
    dialog = _restore_crosscut(page)
    playwright.expect(
        dialog.locator("[data-crosscut-shot] strong, [data-crosscut-shot] p")
    ).to_have_text(original)
    playwright.expect(dialog.get_by_role("button", name="撤销换镜")).to_have_count(0)
    assert RUN_A in state["inspects"] and RUN_B in state["inspects"]
    consent = dialog.get_by_role("checkbox", name="已重新核对恢复的镜头")
    playwright.expect(consent).not_to_be_checked()
    playwright.expect(_confirm(dialog)).to_be_disabled()
    consent.check()
    playwright.expect(_confirm(dialog)).to_be_enabled()
    dialog.get_by_role("button", name="换一个第二镜").click()
    playwright.expect(second).to_contain_text("果实")
    playwright.expect(consent).not_to_be_checked()
    dialog.get_by_role("button", name="撤销换镜").click()
    playwright.expect(second).to_contain_text("木材")
    assert not state["posts"]
    consent.check()
    with page.expect_response(f"**{MANUAL_PLAN}") as saved:
        _confirm(dialog).click()
    assert saved.value.request.post_data_json["clips"][1]["startUs"] == 9_750_000
    assert saved.value.status == 409
    assert _crosscut_draft(page)[1] == raw  # Unsuccessful submission cannot erase a draft.


def test_crosscut_reopens_stopped_trial_without_replenishing_attempts(crosscut):
    page, dialog, state = crosscut
    state["broken"] = {0, 1, 3, 4}
    _request_crosscut(dialog)
    for attempt in (1, 2):
        playwright.expect(dialog.get_by_role("status")).to_contain_text(f"{attempt}/3")
        dialog = _restore_crosscut(page)
        playwright.expect(dialog.get_by_role("status")).to_contain_text(f"{attempt}/3")
        assert len(state["attempted"]) == attempt
        dialog.get_by_role("button", name="换下一候选再核对").click()
    playwright.expect(dialog.get_by_role("status")).to_contain_text("3 次核对上限")
    dialog = _restore_crosscut(page)
    playwright.expect(dialog.get_by_role("status")).to_contain_text("3 次核对上限")
    playwright.expect(dialog.get_by_role("button", name="换下一候选再核对")).to_have_count(0)
    playwright.expect(_confirm(dialog)).to_be_disabled()
    assert state["attempted"] == [0, 1, 3] and not state["posts"]


def test_crosscut_missing_saved_pick_cannot_fall_back_to_other_available_frame(crosscut):
    page, dialog, state = crosscut
    _request_crosscut(dialog)
    dialog.get_by_role("button", name="换一个第二镜").click()
    playwright.expect(dialog.locator("[data-crosscut-shot='2']")).to_contain_text("木材")
    original = _crosscut_draft(page)
    state["missing_latest"] = True
    dialog = _restore_crosscut(page)
    playwright.expect(dialog.get_by_role("status")).to_contain_text("原候选的事件")
    playwright.expect(dialog.locator("[data-crosscut-shot]")).to_have_count(1)
    playwright.expect(_confirm(dialog)).to_be_disabled()
    assert not state["posts"] and _crosscut_draft(page) == original


def test_crosscut_changed_recording_and_concurrent_edit_are_not_overwritten(crosscut):
    page, dialog, state = crosscut
    _request_crosscut(dialog)
    playwright.expect(_confirm(dialog)).to_be_enabled()
    key, raw = _crosscut_draft(page)
    page.evaluate(
        """([key,raw]) => {
        const other = JSON.parse(raw);
        other.sources[1].sourceSha256 = 'f'.repeat(64);
        localStorage.setItem(key,JSON.stringify(other));
    }""",
        [key, raw],
    )
    other = _crosscut_draft(page)
    _confirm(dialog).click()
    playwright.expect(dialog.get_by_role("alert")).to_contain_text("其他窗口已更新")
    dialog = _restore_crosscut(page)
    playwright.expect(dialog.get_by_role("status")).to_contain_text("录像或分析版本已变化")
    playwright.expect(_confirm(dialog)).to_be_disabled()
    assert not state["posts"] and _crosscut_draft(page) == other
    page.once("dialog", lambda prompt: prompt.accept())
    dialog.get_by_role("button", name="丢弃试剪草稿").click()
    playwright.expect(dialog.get_by_label("交叉剪辑需求")).to_be_enabled()
    assert _crosscut_draft(page)[1] is None


def test_crosscut_bridge_requires_exact_endpoints_and_one_containing_candidate(crosscut):
    page, _, state = crosscut
    results = page.evaluate("""async () => {
        const {middleCandidate} = await import("/assets/studio/crosscut_bridge.js");
        const endpoint = (eventId, startUs) => ({runId: "a", sourceSha256: "a".repeat(64),
            eventId, startUs, endUs: startUs + 3000000});
        const first = endpoint("one", 0), last = endpoint("three", 6000000);
        const old = {...endpoint("old", 0), runId: "b", sourceSha256: "b".repeat(64)};
        const next = {...old, eventId: "new", startUs: 4000000, endUs: 7000000};
        const clips = [first, old, last];
        const shots = [first, next, last].map(clip => ({clip, eventId: clip.eventId, frameUs: clip.startUs + 1}));
        const candidate = {...next, candidateId: "c".repeat(64), startUs: 3000000, endUs: 8000000};
        function result(rows, options = [candidate], sourceRunIds = ["a","b"]) {
            try {
                return middleCandidate(rows, shots, {candidates: options, sourceRunIds,
                    candidateManifestSha256: "d".repeat(64)}).eventId;
            } catch (error) { return error.message; }
        }
        return [result(clips), result([{...first, eventId: "changed"}, old, last]),
            result([first, old, {...last, endUs: last.endUs - 1}]),
            result([first, {...old, endUs: old.endUs - 1}, last]),
            result([first, next, last]), result(clips, [candidate], ["a"]),
            result(clips, [candidate, candidate]), result(clips, [{...candidate, endUs: 6999999}]),
            result(clips, [{...candidate, sourceSha256: "0".repeat(64)}])];
    }""")
    assert results[0] == "new"
    assert all("首尾" in message for message in results[1:3])
    assert all("时长不变" in message for message in results[3:5])
    assert "不在本方案" in results[5]
    assert all("不能唯一覆盖" in message for message in results[6:])
    assert not state["posts"]


def test_crosscut_bridge_rejects_ineligible_versions_before_any_source_lookup(crosscut):
    page, _, state = crosscut
    before = list(state["inspects"])
    messages = page.evaluate("""async () => {
        const {trialReplacement} = await import("/assets/studio/crosscut_bridge.js");
        const clip = clipId => ({clipId, speed:{numerator:1, denominator:1},transitionIn:{type:"cut",frames:0}});
        const clips = [clip("first"), clip("mid"), clip("last")];
        const editor = {parentJobId:"parent", planId:"chronological", expectedParentReceiptSha256:"a".repeat(64)};
        const editing = {status:"ready",base:{jobId:"parent",planId:"chronological"},
            clips, editor, subtitleOverrides:[]};
        const context = {active:true, game:"示例", planGame:"示例", workId:"one", planWorkId:"one", runs:[]};
        async function rejected(change = {}, ctx = {}, locks = {}) {
            try { await trialReplacement({...editing,...change}, {...context,...ctx}, locks); }
            catch (error) { return error.message; }
            return "unexpected success";
        }
        return await Promise.all([rejected({dirty:true}), rejected({}, {planWorkId:"two"}),
            rejected({editor:{...editor,expectedParentReceiptSha256:""}}),
            rejected({}, {planGame:"另一款"}), rejected({}, {}, {"clip:mid":true}),
            rejected({editor:{...editor,versionProtection:["clip:mid"]}}),
            rejected({subtitleOverrides:[{clipId:"mid",text:""}]}),
            rejected({clips:clips.with(2,{...clips[2],transitionIn:{type:"fade",frames:8}})}),
            rejected({clips:clips.with(1,{...clips[1],speed:{numerator:2,denominator:1}})})]);
    }""")
    assert all("已保存" in note for note in messages[:3])
    assert "游戏名" in messages[3]
    assert all("受保护" in note for note in messages[4:6])
    assert "手写或隐藏字幕" in messages[6]
    assert all("原速" in note for note in messages[7:])
    assert not state["posts"] and state["inspects"] == before


def test_crosscut_bridge_stops_if_audio_overlays_captions_or_footage_change(crosscut):
    page, _, state = crosscut
    results = page.evaluate("""async () => {
        const {checkProjection} = await import("/assets/studio/crosscut_bridge.js");
        const clips = ["a","b","a"].map((runId,i) => ({
            clipId: "id"+i, eventId:"event"+i, runId, sourceSha256: runId.repeat(64),
            startUs: i*3000000, endUs: (i+1)*3000000, outputStartFrame: i*90, outputFrames: 90,
            speed:{numerator:1,denominator:1}, transitionIn:{type:"cut",frames:0},
        }));
        const shots = clips.map(clip => ({clip, eventId:clip.eventId, frameUs:clip.startUs+5}));
        const request = {clips, candidateManifestSha256: "a".repeat(64),
            replacements:[{targetClipId:"id1",candidateId:"b".repeat(64)}],
            subtitleOverrides:[{clipId:"id2",text:"保留尾镜"}], audioMix:{sourceGainDb:-4},
            narration:{assetJobId:"old",receiptSha256:"e".repeat(64),startFrame:21,gainDb:-6},
            overlays:{items:[{text:"原图层",startFrame:10}]}};
        const tests = [
            () => {}, obj => obj.clips.reverse(), obj => obj.clips[1].endUs--,
            obj => obj.clips[1].clipId = "new", obj => obj.clips[0].eventId = "different",
            obj => obj.clips[1].speed.denominator++, obj => obj.clips[2].transitionIn.frames = 8,
            obj => obj.audioMix.sourceGainDb++, obj => obj.narration.startFrame++,
            obj => obj.narration.assetJobId = "different", obj => obj.overlays.items[0].startFrame++,
            obj => obj.subtitleOverrides.splice(0), obj => obj.candidateManifestSha256 = "0".repeat(64),
            obj => obj.replacements[0].targetClipId = "id0",
        ];
        return tests.map(mutate => {
            const next = structuredClone(request);
            mutate(next);
            try { checkProjection(request, next, shots); return true; } catch { return false; }
        });
    }""")
    assert results == [True] + [False] * 13
    assert not state["posts"]


def _add_same_event_witnesses(state, index, offsets):
    view = state["second"]
    event, original = view["timeline"][index], view["evidence"][index]
    ids = []
    for offset in offsets:
        number = len(view["evidence"])
        frame_id = original["id"].rsplit(":", 1)[0] + f":{number:06d}"
        time = original["startUs"] + offset
        view["evidence"].append(
            {
                **original,
                "id": frame_id,
                "startUs": time,
                "endUs": time,
                "url": original["url"].replace(f"{index:06d}", f"{number:06d}"),
            }
        )
        event["evidenceIds"].append(frame_id)
        ids.append(number)
    return ids


@pytest.mark.parametrize(
    ("ordinal", "index", "start"),
    [
        ("", 0, 4_750_000),
        ("首次", 4, 750_000),
        ("最后一次", 3, 9_750_000),
    ],
)
def test_broken_frame_repair_keeps_exact_event_order_and_ends(crosscut, ordinal, index, start):
    page, dialog, state = crosscut
    # Ignore duplicate instants and either side of the half-open event, even inside the clip.
    duplicate, outside, at_end, alternative = _add_same_event_witnesses(
        state, index, [0, -350_000, 250_000, 100_000]
    )
    state["broken"] = {index, duplicate, outside, at_end}
    _request_crosscut(dialog, REQUEST.replace("采集", ordinal + "采集"))
    consent = dialog.get_by_role("checkbox", name="已核对同一镜头的备用采样帧")
    playwright.expect(consent).to_be_visible()
    playwright.expect(_confirm(dialog)).to_be_disabled()
    assert not state["posts"] and state["attempted"] == [index]
    _, raw = _crosscut_draft(page)
    step = json.loads(raw)["steps"][1]
    picked, rejected = step["pick"], step["failed"][0]
    assert picked["frameId"].endswith(f":{alternative:06d}")
    assert picked["frameUs"] == rejected["frameUs"] + 100_000
    for field in ("eventId", "runId", "sourceSha256", "startUs", "endUs"):
        assert picked[field] == rejected[field]
    assert picked["startUs"] == start and picked["endUs"] == start + 1_000_000
    consent.check()
    dialog = _restore_crosscut(page)
    revived = dialog.get_by_role("checkbox", name="已核对同一镜头的备用采样帧")
    playwright.expect(revived).not_to_be_checked()
    playwright.expect(_confirm(dialog)).to_be_disabled()
    assert _crosscut_draft(page)[1] == raw and not state["posts"]
    revived.check()
    with page.expect_response(f"**{MANUAL_PLAN}") as saved:
        _confirm(dialog).click()
    clip = saved.value.request.post_data_json["clips"][1]
    assert (clip["startUs"], clip["endUs"]) == (start, start + 1_000_000)
    assert state["posts"] == [MANUAL_PLAN]


def test_same_event_witnesses_share_three_attempt_limit_on_restart(crosscut):
    page, dialog, state = crosscut
    first, second, unused = _add_same_event_witnesses(state, 0, [50_000, 100_000, 125_000])
    state["broken"] = {0, first, second, unused}
    _request_crosscut(dialog)
    playwright.expect(dialog.get_by_role("status")).to_contain_text("已达 3 次核对上限")
    dialog = _restore_crosscut(page)
    playwright.expect(dialog.get_by_role("status")).to_contain_text("已达 3 次核对上限")
    playwright.expect(dialog.get_by_role("button", name="换下一候选再核对")).to_have_count(0)
    assert state["attempted"] == [0, first, second] and not state["posts"]


def test_recheck_of_saved_frame_does_not_silently_change_witness(crosscut):
    page, dialog, state = crosscut
    _add_same_event_witnesses(state, 0, [100_000])
    _request_crosscut(dialog)
    playwright.expect(_confirm(dialog)).to_be_enabled()
    original = _crosscut_draft(page)
    state["broken"] = {0}
    dialog = _restore_crosscut(page)
    playwright.expect(dialog.get_by_role("status")).to_contain_text("未改用其他采样帧")
    playwright.expect(_confirm(dialog)).to_be_disabled()
    assert state["attempted"] == [0] and not state["posts"]
    assert _crosscut_draft(page) == original


def test_crosscut_long_edit_binds_only_unique_window_and_checks_every_other_shot(crosscut):
    page, _, state = crosscut
    result = page.evaluate("""async () => {
        const {trialWindow, requireWindow, checkProjection} = await import("/assets/studio/crosscut_bridge.js");
        const clips = ["z","a","b","a","z"].map((runId, i) => ({
            clipId: "id"+i, runId, sourceSha256: runId.repeat(64), eventId: "event"+i,
            startUs: i*3000000, endUs: (i+1)*3000000, outputStartFrame: i*90, outputFrames: 90,
            speed: {numerator:i === 0 ? 2 : 1, denominator:1},
            transitionIn: {type:i === 4 ? "fade" : "cut", frames:i === 4 ? 4 : 0}
        }));
        const target = {...clips[2], startUs:500000, endUs:3500000, eventId:"new"};
        delete target.outputStartFrame; delete target.outputFrames;
        const next = clips.with(2, target);
        const shots = next.slice(1,4).map(clip => ({clip, eventId:clip.eventId, frameUs:clip.startUs+5}));
        const index = trialWindow(clips, shots);
        const editing = {clips, editor:{versionProtection:["clip:id1"]}, subtitleOverrides:[{clipId:"id3",text:"keep"}]};
        requireWindow(editing, {"clip:id4":true}, index);
        const rejection = fn => { try { fn(); return ""; } catch(error) {return error.message;} };
        const guards = [
            rejection(() => trialWindow([...clips, ...clips], shots)),
            rejection(() => requireWindow(editing, {"clip:id2":true}, index)),
            rejection(() => requireWindow({...editing, subtitleOverrides:[{clipId:"id2",text:""}]}, {}, index)),
            rejection(() => requireWindow({...editing,clips:clips.with(3, {...clips[3],transitionIn:clips[4].transitionIn})}, {}, index)),
            rejection(() => requireWindow({...editing,clips:clips.with(1, {...clips[1],speed:clips[0].speed})}, {}, index)),
        ];
        const request = {clips:next.map(({clipId,startUs,endUs,speed,transitionIn}) =>
            ({clipId,startUs,endUs,speed,transitionIn})), insertions:[],
            replacements:[{targetClipId:"id2",candidateId:"b".repeat(64)}],
            subtitleOverrides:editing.subtitleOverrides, candidateManifestSha256:"f".repeat(64)};
        const proposal = {...request,clips:next};
        checkProjection(request, proposal, shots, clips, index);
        const mutations = [
            p=>p.clips[0].runId="a", p=>p.clips[0].sourceSha256="e".repeat(64),
            p=>p.clips[0].transitionIn.frames++, p=>p.clips[4].speed.denominator++,
            p=>p.clips[4].eventId="wrong", p=>p.clips[4].endUs--,
            p=>p.clips[4].clipId="wrong", p=>p.clips.pop(), p=>delete p.insertions,
            p=>p.clips[4].outputStartFrame++, p=>p.clips[1].outputFrames--, p=>p.clips[2].outputFrames=10,
            p=>p.insertions.push({newClipId:"bad"}), p=>p.clips[2].eventId="unchanged"
        ];
        const rejected = mutations.map(change => rejection(() => {
            const altered = structuredClone(proposal); change(altered);
            checkProjection(request, altered, shots, clips, index);
        }));
        return {index, guards, rejected};
    }""")
    assert result["index"] == 2
    assert "多个" in result["guards"][0]
    assert "第 3 镜受保护" in result["guards"][1]
    assert "第 3 镜有手写或隐藏字幕" in result["guards"][2]
    assert all("原速" in message for message in result["guards"][3:])
    assert all("未应用" in message for message in result["rejected"])
    assert not state["posts"]


def test_manual_trial_requires_exact_source_windows_and_preserves_manual_truth(crosscut):
    page, _, state = crosscut
    results = page.evaluate("""async () => {
        const {middleCandidate, checkProjection} = await import("/assets/studio/crosscut_bridge.js");
        const clips = ["a", "b", "a"].map((runId, i) => ({
            clipId: "id"+i, runId, sourceSha256: runId.repeat(64), sourceMode: "manual",
            evidenceIds: [], scriptDraft: "", startUs: i*3000000, endUs: (i+1)*3000000,
            outputStartFrame: i*90, outputFrames: 90, speed:{numerator:1,denominator:1},
            transitionIn:{type:"cut",frames:0}
        }));
        const swap = {clipId: "id1",runId:"b",sourceSha256:clips[1].sourceSha256,
            eventId:"new",candidateId:"e".repeat(64),startUs:6000000,endUs:9000000,
            speed:clips[1].speed,transitionIn:clips[1].transitionIn,evidenceIds:["frame1"]};
        const next = clips.with(1,swap);
        const shots = next.map((clip,i) => ({clip,eventId:clip.eventId || "e"+i,
            frameId:"frame"+i,frameUs:clip.startUs+5}));
        const prior = {...swap, eventId:"old",startUs:3000000,endUs:6000000};
        const manifest = {candidateManifestSha256:"f".repeat(64), sourceRunIds:["a","b"],
            candidates:[prior, swap]};
        const result = (rows = clips, options = manifest.candidates, manual = true) => {
            try { return middleCandidate(rows,shots,{...manifest,candidates:options},manual).eventId; }
            catch(error) { return "blocked"; }
        };
        const request = {planId:"manual",clips:next};
        checkProjection(request,request,shots,clips);
        const rejected = [p=>p.clips[0].eventId = "e0", p=>p.clips[1].evidenceIds = ["other"],
            p=>p.clips[2].scriptDraft = "fake"].map(mutate => {
                const altered = structuredClone(request); mutate(altered);
                try { checkProjection(request,altered,shots,clips); return "accepted"; }
                catch(error) { return "blocked"; }
            });
        return [result(), result(clips,manifest.candidates,false), result(clips,[swap]),
            result(clips,[prior,prior,swap]), result(clips,[prior,{...swap,evidenceIds:[]}]),
            result(clips.with(1,{...clips[1],startUs:4000000,endUs:7000000})),
            result(clips.with(2,{...clips[2],startUs:6000001})), ...rejected];
    }""")
    assert results == ["new", *(["blocked"] * 9)]
    assert not state["posts"]


def test_saved_trim_preserves_verified_frame_and_refuses_ambiguous_windows(crosscut):
    page, _, state = crosscut
    result = page.evaluate("""async () => {
        const {savedTrimCommand} = await import('/assets/studio/clipedit.js');
        const {savedTrialIndex, retainedRange} = await import('/assets/studio/crosscut_bridge.js');
        const shots = ids => [...ids].map((id,i) => ({
            runId:id, sourceSha256:id.repeat(64), startUs:i*3000000, endUs:(i+1)*3000000
        }));
        const clip = {startUs:1500000,endUs:4500000};
        const denied = fn => {try {fn();return false;} catch {return true;}};
        return [
            savedTrimCommand("保留开头旁白，中间缩短 1 秒"),
            savedTrimCommand("请保留开头旁白，第二段短两秒。"),
            savedTrimCommand("中间缩短一秒"),
            ...["将第二段缩短1秒","不保留开头旁白，中间短2秒","中间缩短3秒","中间缩短1秒，删掉旁白"].map(savedTrimCommand),
            savedTrialIndex(shots("cabac")), savedTrialIndex(shots("aba")),
            ...["abc", "aaa", "ababa"].map(ids=>denied(()=>savedTrialIndex(shots(ids)))),
            retainedRange(clip, 3000000, 1, 30),
            retainedRange(clip, 3000000, 2, 30),
            retainedRange(clip, 4499999, 2, 30),
            denied(()=>retainedRange(clip,4500000,2,30)),
            denied(()=>retainedRange({...clip,endUs:3800000},3000000,2,30))
        ];
    }""")
    assert result == [
        {"keepVoice": True, "second": False, "trim": 1},
        {"keepVoice": True, "second": True, "trim": 2},
        {"keepVoice": False, "second": False, "trim": 1},
        None,
        None,
        None,
        None,
        2,
        1,
        True,
        True,
        True,
        {"startUs": 1500000, "endUs": 3500000},
        {"startUs": 2500000, "endUs": 3500000},
        {"startUs": 3500000, "endUs": 4500000},
        True,
        True,
    ]
    assert not state["posts"]


def test_saved_trim_selects_only_the_requested_absolute_shot(crosscut):
    page, _, state = crosscut
    result = page.evaluate("""async () => {
        const {savedTrimCommand} = await import('/assets/studio/clipedit.js');
        const {savedTrialIndex, trialTrim} = await import('/assets/studio/crosscut_bridge.js');
        const clips = [..."ababa"].map((runId,i)=>({
            runId, sourceSha256:runId.repeat(64), clipId:"clip"+i,
            startUs:i*3000000, endUs:(i+1)*3000000, outputStartFrame:i*90, outputFrames:90,
            speed:{numerator:1,denominator:1},transitionIn:{type:"cut",frames:0}
        }));
        const parse = (target) => savedTrimCommand("保留开头旁白，第"+target+"缩短一秒");
        const choose = (n, rows=clips) => {
            try {return savedTrialIndex(rows,n);} catch {return null;}
        };
        const command = savedTrimCommand("帮我保留开头旁白，把第四个镜头缩短两秒。");
        const context = {active:true,game:"a",planGame:"a"};
        const editing = {status:"ready",base:{jobId:"parent",planId:"plan"},clips,
            editor:{parentJobId:"parent",planId:"plan",expectedParentReceiptSha256:"f".repeat(64),fps:30},
            audio:{mix:{}},overlays:[],subtitleOverrides:[]};
        const errors = [];
        for (const mutate of [
            x=>x.editor.versionProtection=["clip:clip3"], x=>x.subtitleOverrides=[{clipId:"clip3",text:""}],
            x=>x.audio.mix.sourceEnvelope=[{frame:270}], x=>x.overlays=[{endFrame:271}],
        ]) {
            const next=structuredClone(editing); mutate(next);
            try {await trialTrim(next,context,{},null,null,command); errors.push("accepted");}
            catch (error) {errors.push(error.message);}
        }
        return {command,errors,
            ordinals:["2镜","三镜头","4镜","十镜","二十一镜","九十九镜","一百镜"].map(x=>parse(x)?.ordinal),
            malformed:["0镜","04镜","1 2镜","二三镜","一十镜","十十镜","四段","四镜再把第2镜"].map(parse),
            plain:savedTrimCommand("第4镜缩短1秒"),
            indices:[2,3,4].map(n=>choose(n)),
            blocked:[...[undefined,0,1,5,6,null,"4",3.5].map(n=>choose(n)),
                choose(4,clips.with(4,{...clips[4],sourceSha256:"c".repeat(64)})),
                choose(4,clips.with(3,{...clips[3],sourceSha256:clips[2].sourceSha256})),
                choose(4,clips.with(4,{...clips[4],startUs:8999999}))],
            earlierUnordered:choose(4,clips.with(0,{...clips[0],endUs:8000000}))};
    }""")
    assert result["command"] == {"keepVoice": True, "ordinal": 4, "trim": 2}
    assert result["ordinals"] == [2, 3, 4, 10, 21, 99, 100]
    assert result["malformed"] == [None] * 8
    assert result["plain"] is None
    assert result["indices"] == [1, 2, 3]
    assert result["blocked"] == [None] * 11
    assert result["earlierUnordered"] == 3
    terms = ["第 4 镜受保护", "第 4 镜有手写", "关键帧", "图层"]
    assert all(term in message for term, message in zip(terms, result["errors"], strict=True))
    assert not state["posts"]


def test_numbered_trim_rechecks_the_same_window_before_confirmation(crosscut, crosscut_media):
    page, _, state = crosscut
    _, runs, raw, _ = crosscut_media
    views = deepcopy(raw)
    candidates = []
    for run, index in [(RUN_A, 0), (RUN_B, 0), (RUN_A, 1)]:
        event = views[run]["timeline"][index]
        event["endUs"] = event["startUs"] + 3_000_000
        candidates.append(
            {
                **event,
                "runId": run,
                "sourceSha256": views[run]["media"]["sha256"],
                "candidateId": str(len(candidates) + 1) * 64,
            }
        )
    manifest = {
        "candidates": candidates,
        "sourceRunIds": [RUN_A, RUN_B],
        "candidateManifestSha256": "a" * 64,
    }
    page.route(
        "**/api/inspect?*",
        lambda route: route.fulfill(
            json=views[parse_qs(urlsplit(route.request.url).query)["run"][0]]
        ),
    )
    page.route("**/api/creation/work-scope?*", lambda route: route.fulfill(json={"workId": "work"}))
    page.route(
        "**/api/creation/jobs/parent/candidates?*", lambda route: route.fulfill(json=manifest)
    )
    previews = []

    def preview(route):
        body = route.request.post_data_json
        previews.append(body)
        route.fulfill(json=body)

    page.route("**/api/creation/draft-restore-preview", preview)
    result = page.evaluate(
        """async ([runs,candidates]) => {
        const {savedTrimCommand} = await import('/assets/studio/clipedit.js');
        const {trialTrim} = await import('/assets/studio/crosscut_bridge.js');
        const {editTimeline} = await import('/assets/studio/preview.js');
        const clips = [candidates[0],candidates[1],...candidates].map((row,i)=>({
            ...row, clipId:"clip"+i,outputStartFrame:i*90,outputFrames:90,
            speed:{numerator:1,denominator:1},transitionIn:{type:"cut",frames:0}
        }));
        const narration = {assetJobId:"asset",receiptSha256:"f".repeat(64),startFrame:21,gainDb:-6};
        const asset = {...narration,sampleCount:40000,sampleRate:16000};
        const editing = {status:"ready",base:{jobId:"parent",planId:"plan"},clips,project:"artifacts/project",
            editor:{parentJobId:"parent",planId:"plan",expectedParentReceiptSha256:"e".repeat(64),fps:30},
            audio:{narration,asset,mix:{}},overlays:[],subtitleOverrides:[],bounds:{}};
        const context = {active:true,game:"a",planGame:"a",workId:"work",planJobId:"parent",runs};
        const fields = ({clips}) => ({clips,narration,narrationAsset:asset,bounds:{}});
        const check = (text,expected) => trialTrim(editing,context,{"clip:clip1":true},fields,
            new AbortController().signal,savedTrimCommand(text),expected);
        const totals = [];
        for (const text of ["保留开头旁白，第4镜缩短1秒","保留开头旁白，第四个镜头缩短两秒"]) {
            const {trial} = await check(text);
            const draft = await check(text,trial);
            totals.push(editTimeline(draft.clips,30).map(c=>c.outFrames));
            try {await check(text,{...trial,index:1}); throw Error("stale trial accepted");}
            catch (error) {if (!error.message.includes("重新预览")) throw error;}
        }
        return totals;
    }""",
        [runs, candidates],
    )
    assert result == [[90, 90, 90, 60, 90], [90, 90, 90, 30, 90]]
    assert len(previews) == 4
    assert all(row["narration"]["startFrame"] == 21 for row in previews)
    assert not state["posts"]


def test_saved_trim_rechecks_every_clip_and_voice_before_application(crosscut):
    page, _, state = crosscut
    answers = page.evaluate("""async () => {
        const {checkTrimProjection,trialTrim} = await import('/assets/studio/crosscut_bridge.js');
        const clips = [..."cabac"].map((runId,i)=>({
            runId, sourceSha256:runId.repeat(64), clipId:"clip"+i, eventId:"event"+i,
            startUs:i*3000000, endUs:(i+1)*3000000, outputStartFrame:i*90,outputFrames:90,
            speed:{numerator:1,denominator:1},transitionIn:{type:"cut",frames:0}
        }));
        const narration = {assetJobId:"asset",receiptSha256:"a".repeat(64),startFrame:21,gainDb:-6};
        const asset = {...narration,sampleCount:40000,sampleRate:16000};
        const editor = {parentJobId:"parent",planId:"chronological",expectedParentReceiptSha256:"a".repeat(64),fps:30};
        const editing = {status:"ready",base:{jobId:"parent",planId:editor.planId}, editor, clips, bounds:{},
            audio:{narration,asset,mix:{}},overlays:[],subtitleOverrides:[]};
        const request = {clips:clips.with(2,{...clips[2],endUs:8000000}),narration, audioMix:{sourceGainDb:-6},
            replacements:[],candidateManifestSha256:null, subtitleOverrides:[], overlays:{items:[]}};
        const proposal = {...request,narrationAsset:asset,bounds:{}};
        checkTrimProjection(editing,request,proposal,2,1);
        const mutations = [
            p=>p.narration.startFrame++, p=>p.narrationAsset.sampleCount--, p=>p.clips[0].eventId="other",
            p=>p.clips[4].outputStartFrame++, p=>p.clips[3].startUs++, p=>p.clips[2].endUs--,
            p=>p.replacements.push({}), p=>p.audioMix.sourceGainDb++, p=>p.subtitleOverrides.push({}),
            p=>p.clips[2].sourceSha256="other", p=>p.bounds.new=true,
        ];
        for (const mutate of mutations) {
            const next=structuredClone(proposal);mutate(next);
            try {checkTrimProjection(editing,request,next,2,1); return ["accepted mutation"];} catch {}
        }
        const messages=[];
        for(const mutate of [
            x=>x.audio.narration=null, x=>x.audio.asset.sampleCount=90000,
            x=>x.audio.narration.startFrame=90, x=>x.audio.mix.sourceEnvelope=[{frame:180}],
            x=>x.overlays=[{endFrame:181}], x=>x.editor.versionProtection=["clip:clip2"],
            x=>x.subtitleOverrides=[{clipId:"clip2",text:""}],
        ]) {
            const next=structuredClone(editing);mutate(next);
            try {
                await trialTrim(next,{active:true,game:"a",planGame:"a"},{},null,null,{trim:1,keepVoice:true});
                messages.push("unexpected success");
            } catch (e) {messages.push(e.message);}
        }
        return messages;
    }""")
    expected = ["开头旁白", "旁白未从首镜", "旁白未从首镜", "关键帧", "图层", "受保护", "字幕"]
    assert all(term in message for term, message in zip(expected, answers, strict=True))
    assert not state["posts"]


def test_invalid_sample_explains_failure_and_preserves_cancellation(crosscut):
    page, _, state = crosscut
    page.route(
        "**/broken-frame.png", lambda route: route.fulfill(content_type="image/png", body=b"bad")
    )
    messages = page.evaluate("""async () => {
        const {verifyFrame} = await import('/assets/studio/crosscut.js');
        const messages = [], controller = new AbortController();
        for (const abort of [false,true]) {
            if (abort) controller.abort();
            try { await verifyFrame({thumb:'/broken-frame.png'},controller.signal); }
            catch (error) { messages.push(abort ? error.name : error.message); }
        }
        return messages;
    }""")
    assert messages == ["镜头采样帧无法解码，请检查原素材后重试。", "AbortError"]
    assert not state["posts"]


def test_saved_match_requires_absolute_target_single_positive_term_and_explicit_timing(crosscut):
    page, _, state = crosscut
    result = page.evaluate("""async () => {
        const {savedMatchCommand:parse} = await import('/assets/studio/clipedit.js');
        const request = term => "保留开头旁白，把第2镜换成" + term + "（等长）";
        return [parse(request("采集")), parse("请保留开头旁白，第四个镜头换成攀爬(等长)。"),
            parse("保留开头旁白，把第2镜换成采集并缩短1秒"),parse("保留开头旁白，把第四个镜头换成攀爬，并缩短两秒。"),
            ...["首次采集","最后一次采集","最早采集","可能采集","不采集","换成攻击","采集和攻击",
                "采集然后删第3镜","候选3","采集，取消旁白",""].map(term=>parse(request(term))),
            ...["第2镜换成采集（等长）","保留开头旁白，把第2镜换成采集","保留开头旁白，换成采集（等长）",
                request("采集")+"，再删除第一镜",
                ...["首次采集并缩短1秒","采集和攻击并缩短1秒","采集并缩短3秒","采集并缩短0秒",
                    "采集（等长）并缩短1秒","采集并缩短1秒再删第3镜"].map(end=>"保留开头旁白，把第2镜换成"+end)
            ].map(parse)];
    }""")
    assert result[:4] == [
        {"ordinal": 2, "keepVoice": True, "term": "采集"},
        {"ordinal": 4, "keepVoice": True, "term": "攀爬"},
        {"ordinal": 2, "keepVoice": True, "term": "采集", "trim": 1},
        {"ordinal": 4, "keepVoice": True, "term": "攀爬", "trim": 2},
    ]
    assert result[4:] == [None] * 21
    assert not state["posts"]


def _match_fixture(page, crosscut_media, *, multiple=False):
    _, runs, raw, _ = crosscut_media
    views = deepcopy(raw)
    entries = []
    for run, index, start, fact in [
        (RUN_A, 0, 0, "攻击"),
        (RUN_B, 0, 3, "对话"),
        (RUN_A, 1, 5, "再次攻击"),
        (RUN_B, 1, 0, "并未采集"),
        (RUN_B, 2, 6, "角色采集草药"),
        (RUN_B, 3, 10, "角色采集木材"),
    ]:
        event = views[run]["timeline"][index]
        event.update(startUs=start * 1_000_000, endUs=(start + 3) * 1_000_000, displayFacts=[fact])
        event["mechanicTags"] = ["采集"]
        views[run]["evidence"][index]["startUs"] = event["startUs"] + 1_000_000
        entries.append(
            dict(
                event,
                runId=run,
                sourceSha256=views[run]["media"]["sha256"],
                candidateId=str(len(entries) + 1) * 64,
            )
        )
    if multiple:
        event_id = entries[0]["eventId"][:-6] + "000004"
        frame_id = entries[0]["evidenceIds"][0][:-6] + "000004"
        last = dict(
            views[RUN_A]["timeline"][0],
            eventId=event_id,
            startUs=10_000_000,
            endUs=13_000_000,
            displayFacts=["到达村庄"],
            evidenceIds=[frame_id],
        )
        views[RUN_A]["timeline"].append(last)
        views[RUN_A]["evidence"].append({"id": frame_id, "kind": "image", "startUs": 11_000_000})
        page.route(
            "**/api/evidence?*000004",
            lambda route: route.fulfill(body=crosscut_media[3], content_type="image/png"),
        )
        entries.append(
            dict(last, runId=RUN_A, sourceSha256=entries[0]["sourceSha256"], candidateId="7" * 64)
        )
        entries[5]["displayFacts"] = views[RUN_B]["timeline"][3]["displayFacts"] = ["角色打开背包"]
    for candidate in entries:
        candidate["sourceClock"] = deepcopy(views[candidate["runId"]]["media"]["sourceClock"])
    manifest = {
        "candidates": entries,
        "sourceRunIds": [RUN_A, RUN_B],
        "candidateManifestSha256": "a" * 64,
    }
    calls = []

    def inspect(route):
        params = parse_qs(urlsplit(route.request.url).query)
        assert not params.get("query") and not params.get("partial")
        route.fulfill(json=views[params["run"][0]])

    def preview(route):
        body = route.request.post_data_json
        calls.append(body["replacements"])
        assert len(body["replacements"]) == 1
        route.fulfill(json=body)

    page.route("**/api/inspect?*", inspect)
    page.route("**/api/creation/work-scope?*", lambda route: route.fulfill(json={"workId": "work"}))
    page.route(
        "**/api/creation/jobs/parent/candidates?*", lambda route: route.fulfill(json=manifest)
    )
    page.route("**/api/creation/draft-restore-preview", preview)
    page.evaluate(
        """async ([runs,entries]) => {
        const {savedMatchCommand} = await import('/assets/studio/clipedit.js');
        const {trialMatch} = await import('/assets/studio/crosscut_bridge.js');
        const order = entries.length === 7 ? [0,1,2,5,6] : [0,1,2];
        const clips = order.map((key,i)=>({...entries[key],clipId:"c"+i,outputStartFrame:i*90,outputFrames:90,
            speed:{numerator:1,denominator:1},transitionIn:{type:"cut",frames:0}}));
        const narration = {assetJobId:"asset",receiptSha256:"f".repeat(64),startFrame:15,gainDb:-6};
        const asset = {...narration,sampleCount:32000,sampleRate:16000};
        const bounds = Object.fromEntries(clips.map(c=>[c.clipId,{startUs:c.startUs,endUs:c.endUs}]));
        const editing = {status:"ready",base:{jobId:"parent",planId:"plan"},clips,project:"artifacts/project",
            editor:{parentJobId:"parent",planId:"plan",expectedParentReceiptSha256:"e".repeat(64),fps:30},
            audio:{narration,asset,mix:{}},overlays:[],subtitleOverrides:[],bounds};
        const context = {active:true,game:"a",planGame:"a",workId:"work",planJobId:"parent",runs};
        window.checkMatch = async (expected,mutate=()=>{},timing="（等长）",picked,key="第2镜",locks={},choice,capture=false) => {
            const command = savedMatchCommand("保留开头旁白，把"+key+"换成采集"+timing);
            if (choice) command.choice = choice;
            const fields = ({clips,candidateManifestSha256,replacements}) => {
                const [id] = Object.keys(replacements), i=Number(id.slice(1));
                const target = entries.find(e=>e.candidateId===replacements[id]);
                const clip = {...target,clipId:id,speed:clips[i].speed,transitionIn:clips[i].transitionIn,
                    startUs:clips[i].startUs,endUs:clips[i].endUs};
                const request = {clips:clips.with(i,clip),narration,narrationAsset:asset,candidateManifestSha256,
                    replacements:[{targetClipId:id,candidateId:target.candidateId}],
                    bounds:{...bounds,[id]:{startUs:target.startUs,endUs:target.endUs}}};
                const copy = structuredClone(request);
                mutate(copy);
                return copy;
            };
            try {return await trialMatch(editing,context,locks,fields,new AbortController().signal,command,expected,picked);}
            catch (error) {return capture && error.matches || error.message;}
        };
    }""",
        [runs, entries],
    )
    return calls, views, manifest


def test_saved_match_needs_no_trial_and_rechecks_exact_approved_frame(crosscut, crosscut_media):
    page, _, state = crosscut
    calls, views, manifest = _match_fixture(page, crosscut_media)
    assert _crosscut_draft(page) == [None, None]
    result = page.evaluate("checkMatch()")
    assert "角色采集草药" in result["detail"] and "0.500–2.500 秒" in result["detail"]
    assert [c["startUs"] for c in result["clips"]] == [0, 6_000_000, 5_000_000]
    trial = result["trial"]
    assert page.evaluate("t => checkMatch(t)", trial) == result
    assert calls == [[{"targetClipId": "c1", "candidateId": "5" * 64}]] * 2
    for mutation in (
        "r.clips[0].scriptDraft='变更'",
        "r.clips[2].rangeProvenance={}",
        "r.clips[1].evidenceIds=[]",
        "r.narrationAsset.sampleCount=7",
        "r.bounds.c1.startUs=0",
    ):
        message = page.evaluate(f"t => checkMatch(t,r=>{mutation})", trial)
        assert "未应用" in message
    state["broken"] = [2]
    assert "无法解码" in page.evaluate("t => checkMatch(t)", trial)
    state["broken"] = []
    views[RUN_B]["timeline"][2]["displayFacts"] = ["并未采集"]
    assert "重新预览" in page.evaluate("t => checkMatch(t)", trial)
    views[RUN_B]["timeline"][2].update(displayFacts=["采集"], uncertainty="模糊")
    manifest["candidates"][-1]["uncertainty"] = "低清"
    assert "没有未使用" in page.evaluate("checkMatch()")
    assert len(calls) == 7 and _crosscut_draft(page) == [None, None] and not state["posts"]


def test_single_swap_binds_four_frames_observations_and_clock(crosscut, crosscut_media):
    page, _, state = crosscut
    calls, views, manifest = _match_fixture(page, crosscut_media)
    trial = page.evaluate("checkMatch()")["trial"]
    assert all(len(item["frameSha256"]) == 64 for item in [*trial["proof"], trial])
    assert len(trial["evidence"]) == 64
    for item in [*trial["proof"], trial["attempts"][-1]]:
        match = "**/api/evidence?*" + urlencode({"id": item["frameId"]})
        page.route(
            match,
            lambda route: route.fulfill(body=crosscut_media[3] + b"x", content_type="image/png"),
        )
        try:
            assert "重新预览" in page.evaluate("t => checkMatch(t)", trial)
        finally:
            page.unroute(match)
    event = views[RUN_B]["timeline"][2]
    event["displayFacts"].append("实际未采集")
    assert "相互矛盾" in page.evaluate("t => checkMatch(t)", trial)
    assert "相互矛盾" in page.evaluate("checkMatch()")
    event["displayFacts"].pop()
    event["observableFacts"] = ["采集尚未开放"]
    assert "相互矛盾" in page.evaluate("t => checkMatch(t)", trial)
    del event["observableFacts"]
    row = manifest["candidates"][4]
    row["evidenceIds"] = [*row["evidenceIds"], "added-after-preview"]
    assert "重新预览" in page.evaluate("t => checkMatch(t)", trial)
    row["evidenceIds"].pop()
    row["sourceClock"]["videoStartUs"] += 1
    assert "时钟" in page.evaluate("t => checkMatch(t)", trial)
    assert len(calls) == 1 and not state["posts"]


def test_legacy_visual_swap_is_readable_but_requires_a_new_preview(crosscut, crosscut_media):
    page, _, state = crosscut
    calls, _, _ = _match_fixture(page, crosscut_media)
    result = page.evaluate("""async () => {
        const {openMatch,readMatch,updateMatch} = await import('/assets/studio/crosscut_drafts.js');
        const {savedMatchCommand} = await import('/assets/studio/clipedit.js');
        const {trial} = await checkMatch();
        delete trial.evidence;
        delete trial.frameSha256;
        for (const row of trial.proof) delete row.frameSha256;
        let slot = await openMatch("old-single");
        await updateMatch(slot,trial,()=>true,next=>slot=next);
        const {command, expected} = await readMatch(slot,savedMatchCommand);
        const message = await checkMatch(expected);
        return [command.term, message, localStorage.getItem(slot.key) === slot.raw];
    }""")
    assert result[0] == "采集" and "重新预览" in result[1] and result[2]
    assert len(calls) == 1 and not state["posts"]


def test_saved_match_only_retries_once_on_preview_decode_failure(crosscut, crosscut_media):
    page, _, state = crosscut
    calls, _, _ = _match_fixture(page, crosscut_media)
    state["broken"] = [2, 3]
    assert "无法解码" in page.evaluate("checkMatch()")
    assert state["attempted"] == [2, 3] and not calls
    state["broken"] = [2]
    result = page.evaluate("checkMatch()")
    assert "备用帧" in result["detail"] and "角色采集木材" in result["detail"]
    state["broken"] = []
    assert page.evaluate("t => checkMatch(t)", result["trial"]) == result
    assert calls == [[{"targetClipId": "c1", "candidateId": "6" * 64}]] * 2
    page.route("**/api/evidence?*000002", lambda route: route.fulfill(status=409))
    assert "采样帧不可用" in page.evaluate("checkMatch()")
    assert len(calls) == 2 and not state["posts"]


def test_visual_match_checkpoint_survives_reload_without_text_or_auto_consent(
    crosscut, crosscut_media
):
    page, _, state = crosscut
    calls, _, _ = _match_fixture(page, crosscut_media)
    state["broken"] = [2]
    snapshot = page.evaluate("""async () => {
        const {openMatch,updateMatch} = await import('/assets/studio/crosscut_drafts.js');
        const data = await checkMatch();
        const slot = await openMatch("private project and work");
        let raw;
        await updateMatch(slot, data.trial, () => true, saved=>raw=saved.raw);
        return {raw, key:slot.key, selected:data.trial.candidate};
    }""")
    assert snapshot["selected"] == "6" * 64
    assert len(calls) == 1
    assert "采集" in snapshot["raw"]
    for private in ("采集木材", "保留开头", "private", "evidence", "frameId", "confirmed", RUN_B):
        assert private not in snapshot["raw"] and private not in snapshot["key"]
    page.reload()
    assert len(calls) == 1 and not state["posts"]
    state["broken"] = []
    # Even if the first sampled image is now usable, recovery keeps the second one.
    calls, views, _ = _match_fixture(page, crosscut_media)
    page.evaluate("""async () => {
        const {openMatch,readMatch} = await import('/assets/studio/crosscut_drafts.js');
        const {savedMatchCommand} = await import('/assets/studio/clipedit.js');
        const slot = await openMatch("private project and work");
        window.resume = async () => checkMatch((await readMatch(slot,savedMatchCommand)).expected);
    }""")
    state["broken"] = [3]
    assert "无法解码" in page.evaluate("resume()")
    assert not calls and not state["posts"]
    state["broken"] = []
    assert page.evaluate("resume()")["trial"]["candidate"] == snapshot["selected"]
    views[RUN_B]["timeline"][3]["displayFacts"] = ["角色采集其他材料"]
    assert "重新预览" in page.evaluate("resume()")
    assert len(calls) == 1
    assert page.evaluate("key => localStorage.getItem(key)", snapshot["key"]) == snapshot["raw"]
    assert not state["posts"]


def test_visual_match_pending_slot_isolated_locked_and_discarded_by_identity(
    crosscut, crosscut_media
):
    page, _, state = crosscut
    _match_fixture(page, crosscut_media)
    result = page.evaluate("""async () => {
        const {openMatch,updateMatch,readMatch} = await import('/assets/studio/crosscut_drafts.js');
        const {savedMatchCommand} = await import('/assets/studio/clipedit.js');
        const {trial} = await checkMatch();
        const first = await openMatch("work-A"), other = await openMatch("work-A");
        const scopeB = await openMatch("work-B"), active = () => true;
        let writes = 0, slot;
        const save = next => { writes++; slot=next; };
        const race = await Promise.allSettled([first,other].map(s=>updateMatch(s,trial,active,save)));
        const kept = slot;
        const errors = [];
        const denied = async cb => {try {await cb(); errors.push("accepted");} catch(e) {errors.push(e.message);}};
        await updateMatch(slot, null, () => false, save);
        const aborted = writes === 1 && localStorage.getItem(slot.key) === slot.raw;
        localStorage.setItem(scopeB.key,slot.raw);
        await denied(async()=>readMatch(await openMatch("work-B"),savedMatchCommand));
        localStorage.setItem(scopeB.key,slot.raw.replace("采集","攻击"));
        await denied(async()=>readMatch(await openMatch("work-B"),savedMatchCommand));
        await updateMatch(slot,null,active,save);
        await updateMatch(slot,trial,active,save);
        await denied(()=>updateMatch(kept,null,active,save));
        const survives = kept.raw !== slot.raw && localStorage.getItem(slot.key) === slot.raw;
        await updateMatch(slot,null,active,save);
        return [race.map(r=>r.status).sort(),aborted,errors,writes,survives,localStorage.getItem(slot.key)];
    }""")
    assert result[0:2] == [["fulfilled", "rejected"], True]
    assert all("已损坏" in msg for msg in result[2][:2]) and "其他页面" in result[2][2]
    assert result[3:] == [4, True, None] and not state["posts"]


def test_visual_match_storage_unavailable_keeps_current_page_only(crosscut, crosscut_media):
    page, _, state = crosscut
    _match_fixture(page, crosscut_media)
    message = page.evaluate("""async () => {
        const {openMatch,updateMatch} = await import('/assets/studio/crosscut_drafts.js');
        const {trial} = await checkMatch(), active=()=>true;
        let slot = await openMatch("work-A"), result;
        const set = Storage.prototype.setItem;
        Storage.prototype.setItem = () => {throw new DOMException("quota", "QuotaExceededError");};
        try {
            await updateMatch(slot,trial,active,next=>slot=next);
            await updateMatch(slot,null,active,next=>result=next.warning);
        } finally {Storage.prototype.setItem=set;}
        await updateMatch(slot,trial,active,next=>slot=next);
        return [result, !slot.warning && slot.raw !== null && localStorage.getItem(slot.key)===slot.raw];
    }""")
    assert "刷新后不能接续" in message[0] and message[1] and not state["posts"]


@pytest.mark.parametrize("trim", [1, 2])
def test_visual_swap_and_trim_make_one_proposal_and_restore_only_exact_timing(
    crosscut, crosscut_media, trim
):
    page, _, state = crosscut
    calls, _, _ = _match_fixture(page, crosscut_media)
    outcome = page.evaluate(
        """async trim => {
        const {openMatch,updateMatch,readMatch} = await import('/assets/studio/crosscut_drafts.js');
        const {savedMatchCommand} = await import('/assets/studio/clipedit.js');
        const timing = "并缩短" + trim + "秒";
        const original = await checkMatch(null,undefined,timing);
        const slot = await openMatch("combined");
        await updateMatch(slot,original.trial,()=>true,()=>{});
        const resumed = await readMatch(await openMatch("combined"),savedMatchCommand);
        const wrong = await checkMatch(resumed.expected,undefined,"（等长）");
        const checked = await checkMatch(resumed.expected,undefined,timing);
        const altered = await checkMatch(checked.trial,r=>r.clips[1].endUs++,timing);
        return {original,checked,wrong,altered,command:resumed.command};
    }""",
        trim,
    )
    assert outcome["command"] == {"ordinal": 2, "term": "采集", "keepVoice": True, "trim": trim}
    assert outcome["original"] == outcome["checked"]
    proposed = outcome["checked"]
    assert f"9.000 → {9 - trim}.000 秒" in proposed["detail"]
    assert "0.500–2.500 秒" in proposed["detail"]
    middle = proposed["clips"][1]
    assert middle["startUs"] == 6_000_000 + trim * 500_000
    assert middle["endUs"] == 9_000_000 - trim * 500_000
    assert middle["startUs"] <= 7_000_000 < middle["endUs"]
    assert "重新预览" in outcome["wrong"] and "未应用" in outcome["altered"]
    assert calls == [[{"targetClipId": "c1", "candidateId": "5" * 64}]] * 3
    assert not state["posts"]


def test_picked_checkpoint_precedes_projection_and_keeps_the_exact_fallback(
    crosscut, crosscut_media
):
    page, _, state = crosscut
    calls, _, _ = _match_fixture(page, crosscut_media)
    state["broken"] = [2]
    result = page.evaluate("""async () => {
        const {openMatch, updateMatch} = await import('/assets/studio/crosscut_drafts.js');
        const slot = await openMatch("interrupted");
        const failed = await checkMatch(null,undefined,"并缩短1秒",async trial => {
            await updateMatch(slot,trial,()=>true,()=>{},"picked");
            throw Error("stop before projection");
        });
        return [failed,localStorage.getItem(slot.key)];
    }""")
    assert result[0] == "stop before projection" and not calls
    raw = result[1]
    record = json.loads(raw)["payload"]
    assert record["phase"] == "picked" and len(record["attempts"]) == 2
    assert not any(key in raw for key in ["采集木材", "保留开头", "evidence", "confirmed", RUN_B])
    page.reload()
    state["broken"] = []
    calls, _, _ = _match_fixture(page, crosscut_media)
    advanced = page.evaluate("""async () => {
        const {openMatch, readMatch, previewMatch} = await import('/assets/studio/crosscut_drafts.js');
        const {savedMatchCommand} = await import('/assets/studio/clipedit.js');
        const slot = await openMatch("interrupted");
        const {expected} = await readMatch(slot,savedMatchCommand);
        const data = await checkMatch(expected,undefined,"并缩短1秒");
        let accepted = 0;
        const advance = trial => previewMatch(slot, trial, ()=>true, ()=>accepted++);
        const errors=[];
        try {await advance({...data.trial,index:7});} catch(e){errors.push(e.message);}
        const set = Storage.prototype.setItem;
        Storage.prototype.setItem = () => {throw new DOMException("quota", "QuotaExceededError");};
        try {await advance(data.trial);} catch(e){errors.push(e.message);}
        finally {Storage.prototype.setItem=set;}
        await previewMatch(slot, data.trial, ()=>false, ()=>accepted++);
        const unchanged = slot.raw === localStorage.getItem(slot.key);
        const race = await Promise.allSettled([advance(data.trial),advance(data.trial)]);
        return {errors, unchanged, accepted, statuses:race.map(r=>r.status).sort(),
            raw:localStorage.getItem(slot.key)};
    }""")
    assert advanced["unchanged"] and advanced["accepted"] == 1 and len(advanced["errors"]) == 2
    assert advanced["statuses"] == ["fulfilled", "rejected"]
    assert json.loads(advanced["raw"])["payload"] == {**record, "phase": "preview"}
    assert calls == [[{"targetClipId": "c1", "candidateId": "6" * 64}]]
    assert not state["posts"]


def test_legacy_preview_and_invalid_checkpoint_phases(crosscut, crosscut_media):
    page, _, state = crosscut
    _match_fixture(page, crosscut_media)
    values = page.evaluate("""async () => {
        const {openMatch,readMatch,updateMatch,previewMatch} = await import('/assets/studio/crosscut_drafts.js');
        const {savedMatchCommand} = await import('/assets/studio/clipedit.js');
        const {payloadHash} = await import('/assets/studio/clip_drafts.js');
        const {trial} = await checkMatch(), slot = await openMatch("legacy");
        await updateMatch(slot,trial,()=>true,()=>{});
        const {payload} = JSON.parse(localStorage.getItem(slot.key));
        const results = [];
        for (const phase of [undefined, "approved", null, false]) {
            payload.phase = phase;
            const raw = JSON.stringify({payload,sha256:await payloadHash(payload)});
            localStorage.setItem(slot.key,raw);
            const saved = await openMatch("legacy");
            try {
                const {command} = await readMatch(saved,savedMatchCommand);
                await previewMatch(saved,trial,()=>true,()=>{});
                results.push([command.term, raw === localStorage.getItem(slot.key)]);
            } catch {results.push(null);}
        }
        return results;
    }""")
    assert values == [["采集", True], None, None, None] and not state["posts"]


def test_original_visual_phrase_targets_only_one_saved_shot_and_binds_both_facts(
    crosscut, crosscut_media
):
    page, _, state = crosscut
    calls, views, _ = _match_fixture(page, crosscut_media, multiple=True)
    saved = page.evaluate("""async () => {
        const {openMatch, updateMatch} = await import('/assets/studio/crosscut_drafts.js');
        const result = await checkMatch(null,undefined,"并缩短1秒",null,"背包的画面");
        const slot = await openMatch("named");
        let raw;
        await updateMatch(slot,result.trial,()=>true,saved=>raw=saved.raw,"picked");
        return {result, raw};
    }""")
    result = saved["result"]
    assert result["trial"]["index"] == 3
    assert "原镜头描述：角色打开背包" in result["detail"]
    assert "15.000 → 14.000" in result["detail"]
    assert [clip["startUs"] for clip in result["clips"]] == [
        0,
        3_000_000,
        5_000_000,
        6_500_000,
        10_000_000,
    ]
    assert "背包" in saved["raw"] and "角色打开" not in saved["raw"] and RUN_B not in saved["raw"]
    assert calls == [[{"targetClipId": "c3", "candidateId": "5" * 64}]]
    page.reload()
    calls, views, _ = _match_fixture(page, crosscut_media, multiple=True)
    page.evaluate("""async () => {
        const {openMatch,readMatch}=await import('/assets/studio/crosscut_drafts.js');
        const {savedMatchCommand}=await import('/assets/studio/clipedit.js');
        const {command,expected}=await readMatch(await openMatch("named"),savedMatchCommand);
        window.recheckName = (key=command.sourceTerm,lock={}) =>
            checkMatch(expected,undefined,"并缩短1秒",null,key+"画面",lock);
    }""")
    assert not calls
    assert page.evaluate("recheckName()") == result
    assert "受保护" in page.evaluate('recheckName("背包",{"clip:c3":true})')
    assert "没有肯定" in page.evaluate('recheckName("草药")')  # Only the replacement contains it.
    views[RUN_B]["timeline"][0]["displayFacts"] = ["检查背包"]
    assert "多个镜头" in page.evaluate('recheckName("背包",{"clip:c1":true})')
    views[RUN_B]["timeline"][0]["displayFacts"] = ["没有打开背包"]
    views[RUN_B]["timeline"][3]["displayFacts"] = ["再次查看背包"]
    assert "重新预览" in page.evaluate("recheckName()")
    views[RUN_B]["timeline"][3].update(displayFacts=["未打开背包"], mechanicTags=["背包"])
    assert "没有肯定" in page.evaluate("recheckName()")
    views[RUN_B]["timeline"][3].update(displayFacts=["角色打开背包"], uncertainty="模糊")
    assert "不确定" in page.evaluate("recheckName()")
    assert len(calls) == 1 and not state["posts"]


def test_original_phrase_rejects_ambiguous_queries(crosscut):
    page, _, state = crosscut
    rejected = page.evaluate("""async () => {
        const {savedMatchCommand:parse}=await import('/assets/studio/clipedit.js');
        return ["未打开背包","最后一次背包","背包和攻击","背包或爬山","第2镜背包","2","采集","中间",""]
            .map(term=>parse("保留开头旁白，把"+term+"画面换成采集（等长）"));
    }""")
    assert rejected == [None] * 9
    assert not state["posts"]


def test_multiple_original_shots_require_one_explicit_choice_and_recheck_all_evidence(
    crosscut,
    crosscut_media,
    tmp_path,
):
    page, _, state = crosscut
    calls, views, manifest = _match_fixture(page, crosscut_media, multiple=True)
    first, _, replacement, last = views[RUN_B]["timeline"][:4]
    first["displayFacts"] = ["检查背包"]
    options = page.evaluate("""async () => {
        window.listOrChoose = (choice,locks={},expected=null) =>
            checkMatch(expected,undefined,"并缩短1秒",null,"背包画面",locks,choice,true);
        return listOrChoose();
    }""")
    assert options["options"] == [
        {"ordinal": 2, "span": "3.000–6.000", "fact": "检查背包", "blocked": ""},
        {"ordinal": 4, "span": "9.000–12.000", "fact": "角色打开背包", "blocked": ""},
    ]
    choose = {"ordinal": 4, "fingerprint": options["fingerprint"]}
    assert "重新预览" in page.evaluate("choice => listOrChoose(choice)", dict(choose, ordinal=3))
    blocked = page.evaluate('() => listOrChoose(undefined,{"clip:c1":true})')
    assert len(blocked["options"]) == 2
    assert "受保护" in blocked["options"][0]["blocked"]
    assert not blocked["options"][1]["blocked"]
    assert "受保护" in page.evaluate(
        """f => listOrChoose({ordinal:2,fingerprint:f},{"clip:c1":true})""", blocked["fingerprint"]
    )
    assert "重新预览" in page.evaluate('c => listOrChoose(c,{"clip:c1":true})', choose)
    for obj, key, changed in [
        (first, "displayFacts", ["未出现背包"]),
        (first, "displayFacts", ["背包整理"]),
        (replacement, "displayFacts", ["采集矿石"]),
        (manifest, "candidateManifestSha256", "b" * 64),
        (manifest["candidates"][4], "candidateId", "d" * 64),
        (manifest["candidates"][4], "evidenceIds", []),
        (views[RUN_B]["evidence"][0], "startUs", 4_000_001),
    ]:
        saved = obj[key]
        obj[key] = changed
        assert "重新预览" in page.evaluate("c => listOrChoose(c)", choose)
        obj[key] = saved
    assert not calls
    # A different decodable PNG with the same event and evidence ids is not the same observation.
    image = tmp_path / "blue.png"
    _ffmpeg("-i", crosscut_media[0] / "采集录像.mp4", "-frames:v", "1", image)

    def blue(route):
        route.fulfill(body=image.read_bytes(), content_type="image/png")

    other = "**/api/evidence?*" + urlencode({"id": first["evidenceIds"][0]})
    page.route(other, blue)
    assert "重新预览" in page.evaluate("c => listOrChoose(c)", choose)
    page.unroute(other, blue)
    last["displayFacts"] = ["角色打开背包"]
    trial = page.evaluate("c => listOrChoose(c)", choose)
    assert trial["trial"]["index"] == 3 and "15.000 → 14.000" in trial["detail"]
    assert page.evaluate("r => listOrChoose(r.command.choice,{},r)", trial["trial"]) == trial
    saved = page.evaluate(
        """async trial => {
        const {openMatch,updateMatch,readMatch,previewMatch} = await import('/assets/studio/crosscut_drafts.js');
        const {savedMatchCommand} = await import('/assets/studio/clipedit.js');
        let slot = await openMatch("double");
        await updateMatch(slot,trial,()=>true,next=>slot=next,"picked");
        const {command,expected} = await readMatch(slot,savedMatchCommand);
        const result = await listOrChoose(command.choice,{},expected);
        await previewMatch(slot,result.trial,()=>true,next=>slot=next);
        return {command, expected, result, raw:slot.raw};
    }""",
        trial["trial"],
    )
    assert saved["command"]["choice"] == choose and saved["result"] == trial
    assert json.loads(saved["raw"])["payload"]["phase"] == "preview"
    assert all(term not in saved["raw"] for term in ["角色打开", "检查背包", RUN_B])
    assert calls == [[{"targetClipId": "c3", "candidateId": "5" * 64}]] * 3
    page.route("**/api/evidence?*" + urlencode({"id": replacement["evidenceIds"][0]}), blue)
    assert "重新预览" in page.evaluate("r => listOrChoose(r.command.choice,{},r.expected)", saved)
    first["displayFacts"] = ["没有背包"]
    assert "重新预览" in page.evaluate("r => listOrChoose(r.command.choice,{},r.expected)", saved)
    assert len(calls) == 3 and not state["posts"]


def test_non_middle_hits_are_listed_but_not_implicitly_skipped(crosscut, crosscut_media):
    page, _, state = crosscut
    calls, views, _ = _match_fixture(page, crosscut_media, multiple=True)
    views[RUN_A]["timeline"][0]["displayFacts"] = ["看见背包"]
    options = page.evaluate("""() =>
        checkMatch(null,undefined,"（等长）",null,"背包画面",{},undefined,true)""")
    assert [r["ordinal"] for r in options["options"]] == [1, 4]
    assert "中镜" in options["options"][0]["blocked"]
    assert not options["options"][1]["blocked"]
    assert not calls and not state["posts"]
