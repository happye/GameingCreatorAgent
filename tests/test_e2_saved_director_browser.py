"""E2: a scripted planner chooses from live observations. No provider or project writes."""

import asyncio
from urllib.parse import urlsplit
from uuid import uuid4

import pytest
from f_mixed_sources import ROOT, http_json, wait_job
from test_inspection_http import workspace
from test_narration_jobs import engine as engine
from test_studio_pair_match_browser import (
    PREVIEW,
    PROJECT,
    RUN_A,
    RUN_B,
    editor,
    pending,
    pw,
    saved_edit,
    seed,
    snapshot,
)

pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
INSTRUCTION = "保留开头旁白，把失败和最后一次成功交叉剪在一起，第二段短两秒"


def without_tail_image(base, parent):
    state = editor(base, parent)
    clips = [
        {key: c[key] for key in ("clipId", "startUs", "endUs", "speed", "transitionIn")}
        for c in state["clips"]
    ]
    clips[-1]["endUs"] = 5_500_000  # Same event and text, but excludes the witness at 6s.
    accepted = http_json(
        base,
        "/api/creation/revisions",
        dict(
            requestId=uuid4().hex,
            parentJobId=parent,
            planId="chronological",
            revisionGuard="new",
            expectedParentReceiptSha256=state["expectedParentReceiptSha256"],
            clips=clips,
            narration=state["narration"],
        ),
    )
    job = wait_job(base, accepted["jobId"])
    assert job["status"] == "completed", job.get("error")
    return job["jobId"]


RUN = """async ({project, jobId, instruction}) => {
    const client = await import('/assets/studio/api.js');
    const {observeCrosscut} = await import('/e2_saved_director.js');
    const {useClipEditor} = await import('/assets/studio/clipedit.js');
    const {render, h} = await import('/assets/vendor/preact.module.js');
    const {workId} = await client.api('/api/creation/work-scope', {projectId:project, jobId});
    const root = document.createElement('div');
    let editing;
    function Host() { editing = useClipEditor(project, workId); return null; }
    render(h(Host), root);
    try {
        const editor = await editing.load(jobId, 'chronological', 'revision');
        const plan = await client.job(editor.ancestry.find(job => job.kind === 'plan').jobId);
        const {runs} = await client.runs(project);
        const trial = {runs, active:true, game:"project", planGame:plan.brief.game,
            workId, planJobId:plan.jobId, planWorkId:plan.workId};
        const calls = [];
        const planner = {complete(request) {
            const prior = request.observations.at(-1);
            const tool = !prior ? "inspect" : prior.tool === "review" ? "preview"
                : prior.flanks.every(f => f.images > 0) ? "review" : "stop";
            calls.push(tool);
            return {tool};
        }};
        const result = await observeCrosscut({editing, trial, locks:{}, instruction,
            planner, signal:new AbortController().signal});
        return {...result, calls};
    } finally { render(null, root); }
}"""


def test_director_reads_real_frame_coverage_before_deciding(tmp_path, engine, monkeypatch):
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    monkeypatch.setenv("no_proxy", "127.0.0.1")
    facts = (
        (RUN_A, "red", [(2, "起跑失败"), (6, "过桥失败")]),
        (RUN_B, "blue", [(2, "地图"), (10, "采集成功"), (14, "潜水成功")]),
    )
    asyncio.run(seed(tmp_path, observations=facts))
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        parent = saved_edit(base, ["起跑失败", "地图", "过桥失败"])
        cropped = without_tail_image(base, parent)
        before = snapshot(tmp_path)
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.route(
                "**/e2_saved_director.js",
                lambda route: route.fulfill(
                    path=ROOT / "scripts/spikes/e2_saved_director.js",
                    content_type="text/javascript",
                ),
            )
            page.goto(base + "/studio")
            posts = []
            page.on(
                "request",
                lambda req: posts.append(urlsplit(req.url).path) if req.method == "POST" else None,
            )

            def run(job):
                return page.evaluate(RUN, dict(project=PROJECT, jobId=job, instruction=INSTRUCTION))

            stopped = run(cropped)
            assert stopped["calls"] == ["inspect", "stop"] and stopped["status"] == "stopped"
            tail = stopped["observations"][0]["flanks"][1]
            assert tail["images"] == 0 and "过桥失败" in tail["facts"]
            assert "proposal" not in stopped and not posts
            ready = run(parent)
            assert ready["calls"] == ["inspect", "review", "preview"]
            assert ready["observations"][0]["flanks"][1] == {**tail, "images": 1}
            assert ready["observations"][1]["frameUs"] == 14_000_000
            proposal = ready["proposal"]
            middle = proposal["clips"][1]
            assert (middle["startUs"], middle["endUs"]) == (13_500_000, 14_500_000)
            assert proposal["narration"] == editor(base, parent)["narration"]
            assert posts == [PREVIEW] and not pending(page) and snapshot(tmp_path) == before
        finally:
            browser.close()
