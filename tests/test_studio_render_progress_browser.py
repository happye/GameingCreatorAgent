"""Real transient export stages on both render routes; no file polling or encoder mocks."""

import asyncio
import json
import shutil
import threading
from pathlib import Path
from uuid import uuid4

import pytest
from f_mixed_sources import (
    FFMPEG,
    FFPROBE,
    http_json,
    plant_completed_runs,
    probe_media,
    run_ffmpeg,
    wait_job,
)
from test_inspection_http import workspace
from test_narration_jobs import VOICE, choice
from test_narration_jobs import engine as engine

from gamingcreator.infrastructure import ffmpeg_render
from gamingcreator.infrastructure.writer_lock import ProjectWriterLock
from gamingcreator.ui.creation_jobs import CreationJobs

pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
PROJECT = "artifacts/project"
STAGES = {
    "clips": "已处理镜头 1/2",
    "encoding": "镜头 2/2，正在合成与编码",
    "verifying": "正在核验成片音画和来源",
}


def seed(tmp_path):
    tools = tmp_path / ".tools/ffmpeg/bin"
    tools.mkdir(parents=True)
    for source in (FFMPEG, FFPROBE):
        if not source.is_file():
            pytest.skip("本机未准备项目内的 FFmpeg 和 FFprobe")
        try:
            (tools / source.name).hardlink_to(source)
        except OSError:
            shutil.copy2(source, tools / source.name)
    footage = tmp_path / "footage"
    footage.mkdir()
    sources = []
    for color in ("red", "green", "blue"):
        target = footage / (color + ".mp4")
        run_ffmpeg(
            [
                "-f",
                "lavfi",
                "-i",
                f"color=c={color}:s=160x90:r=30:d=2",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                str(target),
            ]
        )
        sources.append({"path": target, "name": target.name, "facts": ("游戏画面",)})
    return asyncio.run(plant_completed_runs(tmp_path / PROJECT, sources))


def setup_plan(runs, base):
    brief = dict(
        game="project",
        contentType="highlight",
        platforms=["bilibili"],
        targetDuration=10,
        objective="双源合成",
        audience="新手",
        tone="清楚",
        mandatoryTopics=[],
        exclude=[],
    )
    plan = done(
        base,
        "plans",
        projectId=PROJECT,
        brief=brief,
        runIds=[item["runId"] for item in runs],
        template="chronological",
        fps=30,
    )
    return plan["jobId"]


def done(base, kind, **payload):
    accepted = http_json(base, "/api/creation/" + kind, dict(requestId=uuid4().hex, **payload))
    state = wait_job(base, accepted["jobId"], 90)
    assert state["status"] == "completed", state.get("error")
    return state


def voiced(base, plan):
    snapshot = http_json(base, f"/api/creation/jobs/{plan}/edit?planId=chronological")
    clips = [
        dict(
            clipId=c["clipId"],
            startUs=c["startUs"],
            endUs=c["endUs"],
            speed={"numerator": 1, "denominator": 1},
            transitionIn={"type": "cut", "frames": 0},
        )
        for c in snapshot["clips"][:2]
    ]
    assert len(clips) == 2
    voice = done(base, "narrations", projectId=PROJECT, text="游戏简介。", voiceId=VOICE.voice_id)
    return done(
        base,
        "revisions",
        parentJobId=plan,
        planId="chronological",
        clips=clips,
        expectedParentReceiptSha256=snapshot["expectedParentReceiptSha256"],
        narration=choice(voice),
        revisionGuard="new",
    )["jobId"]


def hold_processes(monkeypatch, fail_part=False):
    # Block just *before* the next subprocess, never around the observer.
    # This also checks that a clip is not counted before FFmpeg returns.
    launch = ffmpeg_render.run_media_process
    arrived = {key: threading.Event() for key in STAGES}
    release = {key: threading.Event() for key in STAGES}

    async def held(args, *rest, **kwargs):
        tool = Path(args[0]).name
        output = Path(args[-1]).name
        stage = (
            "verifying"
            if tool == "ffprobe.exe" and "-count_frames" in args
            else {"part-000001.nut": "clips", "render.partial.mp4": "encoding"}.get(output)
        )
        if stage:
            arrived[stage].set()
            if not release[stage].wait(30):
                raise TimeoutError(f"Test did not release {stage}")
            if fail_part and stage == "clips":
                raise RuntimeError("Injected failure of second part")
        return await launch(args, *rest, **kwargs)

    monkeypatch.setattr(ffmpeg_render, "run_media_process", held)
    return arrived, release


def check_stage(base, job, folder, stage):
    state = http_json(base, "/api/creation/jobs/" + job)
    assert state["status"] == "running" and "artifact" not in state
    assert state.get("renderProgress") == {
        "stage": stage,
        "completedClips": 1 if stage == "clips" else 2,
        "totalClips": 2,
    }
    assert "renderProgress" not in json.loads((folder / "status.json").read_bytes())


def test_real_render_stage_survives_reopening_without_resubmission(tmp_path, monkeypatch, engine):
    pw = pytest.importorskip("playwright.sync_api")
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    runs = seed(tmp_path)
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        plan = setup_plan(runs, base)
        revision = voiced(base, plan)
        browser = runtime.chromium.launch(headless=True)
        arrived, release = hold_processes(monkeypatch)
        page = browser.new_page()
        submissions = []
        page.on(
            "request",
            lambda req: (
                submissions.append(req.post_data_json)
                if req.method == "POST" and req.url.endswith("/api/creation/renders")
                else None
            ),
        )
        try:
            page.goto(f"{base}/studio?project=artifacts%2Fproject&job={revision}")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            pw.expect(page.get_by_text("已保存的版本", exact=True)).to_be_visible()
            page.get_by_role("tab", name="导出", exact=True).click()
            with page.expect_response("**/api/creation/renders") as response:
                page.locator(".export-movie").click()
            job = response.value.json()["jobId"]
            folder = tmp_path / ".cache/workspace/creations/jobs" / job
            for stage, label in STAGES.items():
                assert arrived[stage].wait(18), http_json(base, "/api/creation/jobs/" + job)
                check_stage(base, job, folder, stage)
                pw.expect(page.get_by_text(label)).to_be_visible(timeout=8000)
                if stage == "encoding":
                    page.goto(base + "/studio")
                    page.get_by_role("tab", name="剪辑", exact=True).click()
                    pw.expect(page.get_by_text(label)).to_be_visible(timeout=8000)
                    pw.expect(page.get_by_role("button", name="正在生成…")).to_be_disabled()
                assert len(submissions) == 1 and submissions[0]["revisionJobId"] == revision
                release[stage].set()
            state = wait_job(base, job, 90)
            assert state["status"] == "completed" and "renderProgress" not in state
            pw.expect(page.get_by_role("link", name="下载 MP4")).to_be_visible(timeout=12000)
            receipt = json.loads((folder / "result/receipt.json").read_bytes())
            assert receipt["frames"] == 120 and "renderProgress" not in receipt
            video = probe_media(folder / "result/video.mp4")
            assert (
                int(next(s for s in video["streams"] if s["codec_type"] == "video")["nb_frames"])
                == 120
            )
            assert len(submissions) == 1 and engine.synthesized == 1
        finally:
            for gate in release.values():
                gate.set()
            browser.close()


def test_plan_render_failure_clears_progress_and_bad_observer_does_not_block(tmp_path, monkeypatch):
    runs = seed(tmp_path)
    with workspace(tmp_path) as base:
        plan = setup_plan(runs, base)
        options = dict(planJobId=plan, planId="chronological", width=160, height=90)
        with monkeypatch.context() as local:
            arrived, release = hold_processes(local, fail_part=True)
            job = http_json(base, "/api/creation/renders", dict(requestId=uuid4().hex, **options))[
                "jobId"
            ]
            try:
                assert arrived["clips"].wait(18)
                state = http_json(base, "/api/creation/jobs/" + job)
                assert state["status"] == "running"
                assert state["renderProgress"] == {
                    "stage": "clips",
                    "completedClips": 1,
                    "totalClips": 3,
                }
            finally:
                for gate in release.values():
                    gate.set()
            state = wait_job(base, job, 90)
            assert (
                state["status"] == "failed"
                and "renderProgress" not in state
                and "artifact" not in state
            )

        attempts = []

        def fail(*args):
            attempts.append(args)
            raise RuntimeError("Injected failure of observer")

        def broken_engine(self, directory):
            return ffmpeg_render.FfmpegCreationRenderer(self.repository, progress=fail)

        monkeypatch.setattr(CreationJobs, "render_engine", broken_engine)
        state = done(base, "renders", **options)
        assert attempts == [("clips", 0, 3)] and "renderProgress" not in state
        assert state["artifact"]["sizeBytes"] > 0


def test_only_in_process_and_well_formed_observations_are_visible(tmp_path):
    jobs = CreationJobs(tmp_path)
    job = "a" * 32
    folder = jobs.jobs / job
    folder.mkdir()
    state = dict(jobId=job, kind="render", status="running", renderProgress={"stage": "forged"})
    jobs.save(folder / "status.json", state)
    owner = ProjectWriterLock(folder)
    owner.acquire()
    try:
        renderer = jobs.render_engine(folder)
        for invalid in (
            ("path", 0, 1),
            ("clips", True, 1),
            ("encoding", 1, 2),
            ("clips", -1, 0),
            ("clips", 4, 3),
        ):
            renderer._report(*invalid)
        assert "renderProgress" not in jobs.get(job)
        renderer._report("clips", 2, 3)
        jobs.get(job)["renderProgress"]["stage"] = "mutated"
        assert jobs.get(job)["renderProgress"] == dict(
            stage="clips", completedClips=2, totalClips=3
        )
        assert "renderProgress" not in CreationJobs(tmp_path).get(job)
    finally:
        owner.close()
    state = jobs.get(job)
    assert state["status"] == "interrupted" and "renderProgress" not in state
