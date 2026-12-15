"""A sidecar timeline is a list of complete SRT entries, not ASS layout slices."""

import asyncio
import json
import wave
from uuid import uuid4

import pytest
from f_mixed_sources import http_json, wait_job
from test_inspection_http import workspace
from test_narration_jobs import VOICE, choice
from test_narration_jobs import engine as engine
from test_studio_fcpxml_silent_browser import PROJECT, seed
from test_studio_interaction_gaps_browser import select_clip
from test_studio_render_progress_browser import done
from test_studio_word_export_browser import SEGMENT, add_speech, projection

from gamingcreator.domain.creation_subtitles import parse_srt
from gamingcreator.infrastructure import sapi_narration

pw = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
VOICE_TEXT = "旁白。"


def narrated_revision(base, clips, start):
    plan = done(base, "manual-plans", projectId=PROJECT, clips=clips, game="project")["jobId"]
    draft = http_json(base, f"/api/creation/jobs/{plan}/edit?planId=manual")
    voice = done(base, "narrations", projectId=PROJECT, text=VOICE_TEXT, voiceId=VOICE.voice_id)
    return done(
        base,
        "revisions",
        parentJobId=plan,
        planId="manual",
        clips=[
            {
                **{key: clip[key] for key in ("clipId", "startUs", "endUs")},
                "speed": {"numerator": 1, "denominator": 1},
                "transitionIn": {"type": "cut", "frames": 0},
            }
            for clip in draft["clips"]
        ],
        expectedParentReceiptSha256=draft["expectedParentReceiptSha256"],
        revisionGuard="new",
        narration=choice(voice, start=start, duck="off"),
    )["jobId"]


def assert_track(page):
    buttons = page.locator(".caption-block")
    pw.expect(buttons).to_have_count(2)
    first, second = buttons.nth(0), buttons.nth(1)
    pw.expect(first).to_have_attribute("title", f"00:00.101–00:01.876 · {SEGMENT}")
    pw.expect(second).to_have_attribute("title", f"00:00.400–00:00.700 · {VOICE_TEXT}")
    track = page.locator(".work.edit .track-area")
    pw.expect(track).to_have_css("overflow-y", "auto")
    page.locator(".caption-lane").scroll_into_view_if_needed()
    rows = buttons.evaluate_all("""buttons => buttons.map(button => {
        const box = button.getBoundingClientRect();
        const voice = buttons[1].getBoundingClientRect();
        return document.elementFromPoint(voice.x+voice.width/2,box.y+box.height/2)===button;
    })""")
    assert rows == [True, True]
    picture = page.get_by_label("字幕预览", exact=True)
    second.click()
    pw.expect(page.get_by_role("tab", name="声音", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    pw.expect(picture).to_contain_text(VOICE_TEXT)
    pw.expect(picture).to_contain_text(SEGMENT)
    assert (
        picture.get_by_text(SEGMENT, exact=True).bounding_box()["y"]
        < picture.get_by_text(VOICE_TEXT, exact=True).bounding_box()["y"]
    )
    first.click()
    pw.expect(page.get_by_role("tab", name="镜头", exact=True)).to_have_attribute(
        "aria-selected", "true"
    )
    pw.expect(picture).to_have_text(SEGMENT)
    pw.expect(page.get_by_label("方案预览进度", exact=True)).to_have_value("4")


@pytest.fixture
def measured_voice(engine, monkeypatch):
    async def measured(mode, path, context):
        result = await engine.invoke(mode, path, context)
        if mode != "synthesize":
            return result
        data = json.loads(path.read_text(encoding="utf-8"))
        assert data["captionParts"] == [VOICE_TEXT]
        with wave.open(data["wavPath"], "rb") as stream:
            return json.dumps({"chunkEndBytes": [stream.getnframes() * 2]}).encode()

    monkeypatch.setattr(sapi_narration, "_invoke", measured)
    return engine


def render_and_check_srt(page, base, revision, tmp_path, cues):
    with page.expect_response("**/api/creation/renders") as sent:
        page.locator(".export-movie").click()
    assert sent.value.request.post_data_json["revisionJobId"] == revision
    job = sent.value.json()["jobId"]
    state = wait_job(base, job, 60)
    assert state["status"] == "completed", state.get("error")
    saved = parse_srt(
        (tmp_path / ".cache/workspace/creations/jobs" / job / "result/subtitles.srt").read_text(
            encoding="utf-8"
        )
    )
    assert [(s.start * 1_000_000, s.end * 1_000_000, s.text) for s in saved] == [
        (c["startUs"], c["endUs"], c["text"]) for c in cues
    ]


def test_srt_buttons_keep_exact_times_through_narration(tmp_path, measured_voice):
    [red, _], _track = seed(tmp_path)
    asyncio.run(add_speech(tmp_path, red["runId"], start=101_000))
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        revision = narrated_revision(base, [red], 12)
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1560, "height": 1050})
            page.set_default_timeout(12000)
            page.goto(f"{base}/studio?project=artifacts%2Fproject&job={revision}")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            page.get_by_role("tab", name="导出", exact=True).click()
            select = page.locator(".subtitle-choice")
            _, cues = projection(page, lambda: select.select_option("sidecar"), "sidecar")
            assert [c["text"] for c in cues] == [SEGMENT, VOICE_TEXT], cues
            assert_track(page)
            render_and_check_srt(page, base, revision, tmp_path, cues)
        finally:
            browser.close()


def check_overflow_policy(base, draft, surviving):
    endpoint = "/api/creation/subtitle-preview"
    assert draft["allowSourceOnlyOnOverflow"] is True
    voice = draft["narration"]
    assert voice["startFrame"] == 60
    inherited = {k: v for k, v in draft.items() if k != "narration"}
    for request in (draft, inherited):
        result = http_json(base, endpoint, request)
        assert result["narrationOmitted"] == "too-long"
        assert result["cues"] == surviving
    removed = http_json(base, endpoint, dict(draft, narration=None))
    assert "narrationOmitted" not in removed and removed["cues"] == surviving
    for invalid in (
        {k: v for k, v in draft.items() if k != "allowSourceOnlyOnOverflow"},
        dict(draft, allowSourceOnlyOnOverflow=1),
        dict(draft, narration=dict(voice, receiptSha256="0" * 64)),
        dict(draft, narration=dict(voice, startFrame=-1)),
        dict(draft, narration=dict(voice, startFrame=59)),
        dict(draft, narration=dict(voice, gainDb=-12)),
    ):
        with pytest.raises(RuntimeError, match="HTTP 400"):
            http_json(base, endpoint, invalid)
    save = {
        k: draft[k]
        for k in ("parentJobId", "planId", "expectedParentReceiptSha256", "clips", "narration")
    }
    for flags in ({}, {"allowSourceOnlyOnOverflow": True}):
        with pytest.raises(RuntimeError, match="HTTP 400"):
            http_json(
                base,
                "/api/creation/revisions",
                dict(save, requestId=uuid4().hex, revisionGuard="new", **flags),
            )


def test_overlong_inherited_narration_only_omitted_from_draft_preview(tmp_path, measured_voice):
    clips, _track = seed(tmp_path)
    asyncio.run(add_speech(tmp_path, clips[0]["runId"], start=101_000))
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        revision = narrated_revision(base, clips, 60)
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1560, "height": 1050})
            page.set_default_timeout(12000)
            page.goto(f"{base}/studio?project=artifacts%2Fproject&job={revision}")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            export = page.get_by_role("tab", name="导出", exact=True)
            export.click()
            select = page.locator(".subtitle-choice")
            original, both = projection(page, lambda: select.select_option("sidecar"), "sidecar")
            assert [c["text"] for c in both] == [SEGMENT, VOICE_TEXT]
            select_clip(page, 1)
            delete = page.get_by_role("button", name="删除这段", exact=True)
            draft, surviving = projection(page, delete.click, "sidecar")
            assert surviving == both[:1]
            assert draft["narration"] == original["narration"]
            check_overflow_policy(base, draft, surviving)
            export.click()
            status = page.get_by_role("status", name="字幕预览状态")
            pw.expect(status).to_contain_text("旁白超出片长，暂不显示旁白字幕")
            pw.expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_disabled()
            pw.expect(page.locator(".export-movie")).to_be_disabled()
            block = page.locator(".caption-block")
            pw.expect(block).to_have_text(SEGMENT)
            block.click()
            page.get_by_label("镜头字幕", exact=True).fill("仍可编辑")
            pw.expect(block).to_have_text("仍可编辑")
            undo = page.get_by_role("button", name="撤销一步")
            undo.click()
            pw.expect(block).to_have_text(SEGMENT)
            restored, cues = projection(page, undo.click, "sidecar")
            assert cues == both and restored["narration"] == original["narration"]
            export.click()
            pw.expect(status).not_to_contain_text("旁白超出片长")
            render_and_check_srt(page, base, revision, tmp_path, cues)
            assert measured_voice.synthesized == 1
        finally:
            browser.close()
