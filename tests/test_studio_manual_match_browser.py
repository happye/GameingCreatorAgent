"""One explicit, equal-length change on a hand-picked analysed A/B/A version."""

import asyncio
from uuid import uuid4

import pytest
from f_mixed_sources import http_json, wait_job
from test_inspection_http import workspace
from test_narration_jobs import VOICE, choice
from test_narration_jobs import engine as engine
from test_studio_caption_editor_browser import save_captions
from test_studio_pair_match_browser import PROJECT, RUN_A, RUN_B, pending, pw, seed, snapshot

pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]


def editor(base, job):
    return http_json(base, f"/api/creation/jobs/{job}/edit?planId=manual")


def manual_three(base):
    def post(kind, **body):
        return http_json(base, "/api/creation/" + kind, {"requestId": uuid4().hex, **body})

    work = post("works", projectId=PROJECT)["work"]["workId"]
    runs = http_json(base, f"/api/runs?project={PROJECT}")["runs"]
    sources = {row["id"]: row["sourceSha256"] for row in runs}
    clips = [
        dict(runId=run, sourceSha256=sources[run], startUs=start, endUs=start + 3_000_000)
        for run, start in ((RUN_A, 500_000), (RUN_B, 4_500_000), (RUN_A, 8_500_000))
    ]
    plan = wait_job(
        base,
        post("manual-plans", projectId=PROJECT, game="project", workId=work, clips=clips)["jobId"],
    )
    assert plan["status"] == "completed", plan
    voice = wait_job(
        base,
        post("narrations", projectId=PROJECT, text="开头旁白。", voiceId=VOICE.voice_id)["jobId"],
    )
    original = editor(base, plan["jobId"])
    fields = ("clipId", "startUs", "endUs")
    job = post(
        "revisions",
        parentJobId=plan["jobId"],
        planId="manual",
        revisionGuard="new",
        expectedParentReceiptSha256=original["expectedParentReceiptSha256"],
        clips=[
            dict(
                {key: c[key] for key in fields},
                speed={"numerator": 1, "denominator": 1},
                transitionIn={"type": "cut", "frames": 0},
            )
            for c in original["clips"]
        ],
        narration=choice(voice, start=9),
    )
    saved = wait_job(base, job["jobId"])
    assert saved["status"] == "completed", saved
    return saved["jobId"]


def test_single_manual_swap(tmp_path, engine, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    asyncio.run(seed(tmp_path))
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        parent = manual_three(base)
        old = editor(base, parent)
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_default_timeout(7000)
            page.goto(f"{base}/studio?project=artifacts%2Fproject&job={parent}")
            pw.expect(page.locator('section[aria-label="方案时间轴"] .clip')).to_have_count(3)
            page.get_by_role("tab", name="剪辑", exact=True).click()
            dock = page.locator(".dock.assistant")
            command = "保留开头旁白，第2镜换成采集（等长）"
            files = snapshot(tmp_path)
            prompt = page.get_by_label("一句话修改镜头", exact=True)
            prompt.fill(command.replace("（等长）", "并缩短1秒"))
            dock.get_by_role("button", name="预览改动").click()
            pw.expect(dock.locator(".dock-msg")).to_contain_text("等长替换一处中镜")
            assert not pending(page)
            prompt.fill(command)
            dock.get_by_role("button", name="预览改动").click()
            pw.expect(dock.locator(".dock-msg")).to_contain_text("只替换第 2 镜")
            pw.expect(dock.get_by_role("button", name="应用", exact=True)).to_be_disabled()
            assert len(pending(page)) == 1 and snapshot(tmp_path) == files
            page.reload()
            page.get_by_role("tab", name="剪辑", exact=True).click()
            dock.get_by_role("button", name="重新核对换镜预览").click()
            pw.expect(dock.get_by_role("checkbox")).not_to_be_checked()
            dock.get_by_role("checkbox").check()
            dock.get_by_role("button", name="应用", exact=True).click()
            pw.expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_enabled()
            assert not pending(page) and snapshot(tmp_path) == files
            final = editor(base, save_captions(page))
            assert final["narration"] == old["narration"] and engine.synthesized == 1
            assert final["clips"][1]["scriptDraft"] == "采集木材"
            assert final["clips"][1]["startUs"] == 8_500_000
            assert final["clips"][1]["endUs"] == 11_500_000
            assert final["clips"][::2] == old["clips"][::2]
            assert editor(base, parent) == old
        finally:
            browser.close()
