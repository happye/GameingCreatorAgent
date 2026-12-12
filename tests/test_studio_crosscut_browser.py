"""A cross-recording rough cut uses saved evidence and waits for user confirmation."""

import subprocess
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
        ],
    )
    image = root / "evidence.png"
    _ffmpeg("-i", root / first[0]["sourceName"], "-frames:v", "1", image)
    return root, (first[0], second[0]), {RUN_A: first[1], RUN_B: second[1]}, image.read_bytes()


@pytest.fixture
def crosscut(crosscut_media):
    root, runs, views, image = crosscut_media
    state = {"delay_b": False, "hide_evidence_b": False, "posts": [], "delayed": []}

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
            view = views[run]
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
