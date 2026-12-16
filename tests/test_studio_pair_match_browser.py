"""Two substitutions, one local projection. Only the facts and SAPI engine are fixtures."""

import asyncio
import hashlib
from fractions import Fraction
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import pytest
from f_mixed_sources import ROOT, http_json, run_ffmpeg, wait_job
from test_inspection_http import workspace
from test_narration_jobs import VOICE, choice
from test_narration_jobs import engine as engine
from test_sqlite_store import CONFIG, HASH
from test_studio_caption_editor_browser import save_captions

from gamingcreator.application.media import SamplingParameters
from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.models import SemanticEvent
from gamingcreator.domain.time import SourceRange
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore

pw = pytest.importorskip("playwright.sync_api")
pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
PROJECT = "artifacts/project"
RUN_A, RUN_B = "a" * 32, "b" * 32
PREVIEW = "/api/creation/draft-restore-preview"
COMMAND = "保留开头旁白，第2镜换成采集，第4镜换成潜水（等长）"


async def seed(root, with_alternative=False, *, observations=None):
    jump = "跳跃拾取木材" if with_alternative else "跳跃"
    last = "潜水后跳跃拾取木材" if with_alternative else "潜水"
    project = root / PROJECT
    store = await SqliteTimelineStore.open(project)
    evidence = []
    try:
        for run, color, descriptions in observations or (
            (RUN_A, "red", [(2, "起跑"), (6, "过桥"), (10, "回城")]),
            (
                RUN_B,
                "blue",
                [(2, "地图"), (6, "背包"), (10, "采集木材"), (11, jump), (14, last)],
            ),
        ):
            source = root / "sources" / f"{color}.mp4"
            source.parent.mkdir(exist_ok=True)
            run_ffmpeg(
                [
                    "-f",
                    "lavfi",
                    "-i",
                    f"color=c={color}:s=160x90:r=30:d=17",
                    "-c:v",
                    "libx264",
                    "-pix_fmt",
                    "yuv420p",
                    str(source),
                ]
            )
            bundle = await FfmpegMediaProcessor(ROOT).preprocess(
                source,
                project / "runs" / run / "media",
                SamplingParameters(interval_seconds=Fraction(1), max_width=160, max_frames=18),
                CancellationContext(run, 60),
            )
            await store.create_run(run, bundle.asset, CONFIG)
            await store.begin_stage(run, "media", HASH)
            await store.persist_media_bundle(run, bundle)
            await store.begin_stage(run, "vision", HASH)
            rows = []
            for index, (at, description) in enumerate(descriptions):
                center = at * 1_000_000
                evidence.append(bundle.images[at].evidence_id)
                rows.append(
                    SemanticEvent(
                        f"{run}:{bundle.asset.media_id}:event:{index:06d}",
                        bundle.asset.media_id,
                        run,
                        SourceRange(
                            center - 1_500_000, center + 1_500_000, bundle.asset.duration_us
                        ),
                        (description,),
                        (),
                        (evidence[-1],),
                        "visual",
                        None,
                    )
                )
            await store.persist_timeline(run, "vision", tuple(rows), (), HASH)
            await store.complete_run(run)
    finally:
        await store.close()
    return evidence


def editor(base, job):
    return http_json(base, f"/api/creation/jobs/{job}/edit?planId=chronological")


def saved_edit(base, names=("起跑", "地图", "过桥", "背包", "回城")):
    def post(kind, **kwargs):
        return http_json(base, "/api/creation/" + kind, {"requestId": uuid4().hex, **kwargs})

    def run(kind, **kwargs):
        job = wait_job(base, post(kind, **kwargs)["jobId"])
        assert job["status"] == "completed", job.get("error")
        return job

    brief = dict(
        game="project",
        contentType="highlight",
        platforms=["bilibili"],
        targetDuration=30,
        objective="合成对照",
        audience="新手",
        tone="清楚",
        mandatoryTopics=[],
        exclude=[],
    )
    work = post("works", projectId=PROJECT)["work"]["workId"]
    plan = run(
        "plans",
        workId=work,
        projectId=PROJECT,
        runIds=[RUN_A, RUN_B],
        brief=brief,
        template="chronological",
        fps=30,
    )
    voice = run("narrations", projectId=PROJECT, text="开头旁白。", voiceId=VOICE.voice_id)
    before = editor(base, plan["jobId"])
    by_fact = {c["scriptDraft"]: c for c in before["clips"]}
    clips = [
        dict(
            clipId=row["clipId"],
            startUs=row["startUs"],
            endUs=row["endUs"],
            speed={"numerator": 1, "denominator": 1},
            transitionIn={"type": "cut", "frames": 0},
        )
        for row in (by_fact[name] for name in names)
    ]
    return run(
        "revisions",
        parentJobId=plan["jobId"],
        planId="chronological",
        revisionGuard="new",
        expectedParentReceiptSha256=before["expectedParentReceiptSha256"],
        clips=clips,
        narration=choice(voice, start=9),
    )["jobId"]


def snapshot(root):
    store = root / ".cache/workspace/creations/jobs"
    return {f: hashlib.sha256(f.read_bytes()).digest() for f in store.rglob("*") if f.is_file()}


def open_parent(page, base, parent, count=5):
    page.goto(f"{base}/studio?project=artifacts%2Fproject&job={parent}")
    pw.expect(page.locator('section[aria-label="方案时间轴"] .clip')).to_have_count(count)
    page.get_by_role("tab", name="剪辑", exact=True).click()


def pending(page):
    return page.evaluate(
        "() => Object.keys(localStorage).filter(k=>k.startsWith('studio-saved-match-v'))"
    )


def reject_changed_evidence(page, witness, posts):
    dock = page.locator(".dock.assistant")
    injected = []

    def alter(route):
        if witness is None:
            response = route.fetch()
            assert response.ok
            data = response.json()
            original = next(c for c in data["candidates"] if c["runId"] == RUN_A)
            original["evidenceIds"].append("different-evidence-with-same-event")
            route.fulfill(response=response, json=data)
            injected.append(None)
            return
        if parse_qs(urlsplit(route.request.url).query).get("id") != [witness]:
            route.continue_()
            return
        response = route.fetch()
        assert response.ok
        # A different but still decodable image file, preserving ID, time and pixels.
        route.fulfill(response=response, body=response.body() + b"\x01")
        injected.append(witness)

    before = list(posts)
    url = "**/api/evidence?*" if witness else "**/candidates?*"
    page.route(url, alter)
    try:
        dock.get_by_role("checkbox").check()
        dock.get_by_role("button", name="应用", exact=True).click()
        pw.expect(dock.locator(".dock-msg")).to_contain_text("双镜候选、原画面或版本已变化")
        pw.expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_disabled()
        assert injected == [witness] and posts == before and len(pending(page)) == 1
    finally:
        page.unroute(url, alter)
    dock.get_by_role("button", name="放弃换镜记录").click()
    pw.expect(dock.get_by_role("button", name="放弃换镜记录")).to_have_count(0)
    assert not pending(page)


def reject_conflicting_observation(page):
    def alter(route):
        response = route.fetch()
        data = response.json()
        if data["runId"] == RUN_B:
            target = next(e for e in data["timeline"] if e["displayFacts"][0].startswith("潜水"))
            target["displayFacts"].append("实际未潜水")
        route.fulfill(response=response, json=data)

    page.route("**/api/inspect?*", alter)
    try:
        page.get_by_label("一句话修改镜头", exact=True).fill(COMMAND)
        dock = page.locator(".dock.assistant")
        dock.get_by_role("button", name="预览改动").click()
        pw.expect(dock.locator(".dock-msg")).to_contain_text("相互矛盾")
        assert not pending(page)
    finally:
        page.unroute("**/api/inspect?*", alter)


def check_pair(page, base, parent, posts, root, evidence, alternative):
    dock = page.locator(".dock.assistant")
    msg = dock.locator(".dock-msg")
    save = page.get_by_role("button", name="保存版本", exact=True)
    original = snapshot(root)
    reject_conflicting_observation(page)
    assert not posts
    # Even with a third "木材" hit, the first two conflict. Stop after one correction.
    for word in ("木材",) if alternative else ("木材", "跳跃"):
        page.get_by_label("一句话修改镜头", exact=True).fill(COMMAND.replace("潜水", word))
        dock.get_by_role("button", name="预览改动").click()
        pw.expect(msg).to_contain_text("重复或区间重叠")
        pw.expect(save).to_be_disabled()
        assert not posts and not pending(page)
    command = COMMAND.replace("潜水", "跳跃") if alternative else COMMAND
    # All five original frames, including both old targets and their shared
    # neighbour, plus the two distinct replacement frames.
    # Also change one candidate's evidence list under its original ID, with
    # every original frame still readable and byte-identical.
    # A corrected pair must recheck the discarded overlap as well as its replacement.
    witnesses = (
        (evidence[6], evidence[7])
        if alternative
        else (*(evidence[i] for i in (0, 1, 2, 3, 4, 5, 7)), None)
    )
    for witness in witnesses:
        page.get_by_label("一句话修改镜头", exact=True).fill(command)
        dock.get_by_role("button", name="预览改动").click()
        pw.expect(msg).to_contain_text("第 4 镜")
        reject_changed_evidence(page, witness, posts)
        assert [path for path, _ in posts] == [PREVIEW] and snapshot(root) == original
        posts.clear()
    confirm_pair(page, base, parent, posts, root, command, alternative)


def confirm_pair(page, base, parent, posts, root, command, alternative):
    dock = page.locator(".dock.assistant")
    msg = dock.locator(".dock-msg")
    apply = dock.get_by_role("button", name="应用", exact=True)
    consent = dock.get_by_role("checkbox")
    save = page.get_by_role("button", name="保存版本", exact=True)
    original = snapshot(root)
    old = editor(base, parent)
    page.get_by_label("一句话修改镜头", exact=True).fill(command)
    dock.get_by_role("button", name="预览改动").click()
    pw.expect(msg).to_contain_text("第 4 镜")
    assert len(posts) == 1 and posts[0][0] == PREVIEW and len(posts[0][1]["replacements"]) == 2
    assert len(pending(page)) == 1
    if alternative:
        pw.expect(msg).to_contain_text("第 4 镜首选（9.500–12.500 秒）")
        pw.expect(msg).to_contain_text("已核对下一处匹配")
    consent.check()
    open_parent(page, base, parent)
    dock.get_by_role("button", name="重新核对换镜预览").click()
    pw.expect(consent).not_to_be_checked()
    pw.expect(apply).to_be_disabled()
    consent.check()
    apply.click()
    pw.expect(save).to_be_enabled()
    assert not pending(page) and snapshot(root) == original
    assert [endpoint for endpoint, _ in posts] == [PREVIEW] * 3
    assert posts[0][1] == posts[1][1] == posts[2][1]
    revised = editor(base, save_captions(page))
    last = "潜水后跳跃拾取木材" if alternative else "潜水"
    assert [endpoint for endpoint, _ in posts].count("/api/creation/revisions") == 1
    assert editor(base, parent) == old
    for key in (
        "audioMix",
        "narration",
        "narrationAsset",
        "subtitleOverrides",
        "overlays",
        "versionProtection",
    ):
        assert revised.get(key) == old.get(key)
    for i, clip in enumerate(revised["clips"]):
        if i in (1, 3):
            assert clip["outputFrames"] == 90 and clip["outputStartFrame"] == i * 90
            assert clip["scriptDraft"] == ("采集木材" if i == 1 else last)
            assert clip["startUs"] == (8_500_000 if i == 1 else 12_500_000)
        else:
            assert clip == old["clips"][i]


@pytest.mark.parametrize("alternative", [False, True])
def test_confirm_two_as_one(tmp_path, engine, monkeypatch, alternative):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    evidence = asyncio.run(seed(tmp_path, alternative))
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        parent = saved_edit(base)
        browser = runtime.chromium.launch(headless=True)
        posts = []
        try:
            page = browser.new_page()
            page.on(
                "request",
                lambda req: (
                    posts.append((urlsplit(req.url).path, req.post_data_json))
                    if req.method == "POST"
                    else None
                ),
            )
            open_parent(page, base, parent)
            check_pair(page, base, parent, posts, tmp_path, evidence, alternative)
            assert engine.synthesized == 1 and len(evidence) == 8
        finally:
            browser.close()


@pytest.mark.parametrize("scenario", ["numbered", "crosscut", "retain"])
def test_saved_last_match_shortens_only_one_shot(tmp_path, engine, monkeypatch, scenario):
    crosscut, retained = scenario != "numbered", scenario == "retain"
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    if crosscut:
        facts = (
            (RUN_A, "red", [(2, "起跑失败"), (6, "过桥失败")]),
            (RUN_B, "blue", [(2, "地图"), (10, "采集成功"), (14, "潜水成功")]),
        )
        evidence = asyncio.run(seed(tmp_path, observations=facts))
        command = "保留开头旁白，把失败和最后一次成功交叉剪在一起，第二段短两秒"
    else:
        # Three unused B events mention 木材, with witnesses at 10, 11 and 14 seconds.
        evidence = asyncio.run(seed(tmp_path, with_alternative=True))
        command = "保留开头旁白，把第2镜换成最后一次木材并缩短2秒"
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        parent = (
            saved_edit(base, ["起跑失败", "潜水成功" if retained else "地图", "过桥失败"])
            if crosscut
            else saved_edit(base)
        )
        old, original = editor(base, parent), snapshot(tmp_path)
        count = len(old["clips"])
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            open_parent(page, base, parent, count)
            dock = page.locator(".dock.assistant")
            msg = dock.locator(".dock-msg")
            field = page.get_by_label("一句话修改镜头", exact=True)
            if crosscut:
                field.fill(command.replace("失败", "起跑失败"))
                dock.get_by_role("button", name="预览改动").click()
                pw.expect(msg).to_contain_text("第 3 镜缺少明确的「起跑失败」")
                assert not pending(page) and snapshot(tmp_path) == original
            field.fill(command)

            reads = []

            def missing_latest(route):
                if parse_qs(urlsplit(route.request.url).query).get("id") == [evidence[-1]]:
                    if route.request.resource_type == "fetch":
                        reads.append(route.request.url)
                    return route.fulfill(status=404)
                route.continue_()

            page.route("**/api/evidence?*", missing_latest)
            dock.get_by_role("button", name="预览改动").click()
            pw.expect(msg).to_contain_text("采样帧不可用")
            assert not pending(page)
            retry = dock.get_by_role("button", name="重新核对换镜预览")
            if crosscut:
                dock.get_by_role("button", name="保存核对进度").click()
                pw.expect(retry).to_be_enabled()
                assert len(pending(page)) == 1
                open_parent(page, base, parent, count)
                step = "1/3 镜，停在第 2 镜" if retained else "3/3 镜，停在最晚候选"
                pw.expect(dock).to_contain_text(step)
                pw.expect(dock).to_contain_text(f"须从头核对：「{command}」")
                assert len(reads) == 1
                retry.click()
                pw.expect(msg).to_contain_text("采样帧不可用")
                assert len(reads) == 2 and snapshot(tmp_path) == original
            page.unroute("**/api/evidence?*", missing_latest)
            (retry if crosscut else dock.get_by_role("button", name="预览改动")).click()
            pw.expect(msg).to_contain_text("最晚")
            pw.expect(msg).to_contain_text("13.500–14.500 秒")
            if crosscut:
                pw.expect(msg).to_contain_text("起跑失败（2.000 秒）、过桥失败（6.000 秒）")
            open_parent(page, base, parent, count)
            dock.get_by_role("button", name="重新核对换镜预览").click()
            pw.expect(msg).to_contain_text("13.500–14.500 秒")
            apply = dock.get_by_role("button", name="应用", exact=True)
            pw.expect(apply).to_be_disabled()
            dock.get_by_role("checkbox").check()
            apply.click()
            pw.expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_enabled()
            assert not pending(page) and snapshot(tmp_path) == original
            revised = editor(base, save_captions(page))
            assert editor(base, parent) == old
            for key in ("narration", "narrationAsset", "audioMix"):
                assert revised[key] == old[key]
            clips = revised["clips"]
            assert [c["outputFrames"] for c in clips] == [90, 30] + [90] * (count - 2)
            assert (clips[1]["startUs"], clips[1]["endUs"]) == (13_500_000, 14_500_000)
            assert (clips[1]["eventId"] == old["clips"][1]["eventId"]) is retained
            assert clips[1]["evidenceIds"] == [evidence[-1]]
            for i in (0, *range(2, count)):
                offset = old["clips"][i]["outputStartFrame"] - (60 if i else 0)
                assert clips[i] == {**old["clips"][i], "outputStartFrame": offset}
        finally:
            browser.close()
