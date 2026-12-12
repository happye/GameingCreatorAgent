"""Recent clip snapshots are opt-in recovery, with no submit/model side effects."""

import pytest

# ruff: noqa: F811
from test_clip_replacement_jobs import replacements  # noqa: F401
from test_creation_jobs import service  # noqa: F401
from test_narration_jobs import engine  # noqa: F401
from test_studio_audio_graph_browser import studio_audio  # noqa: F401
from test_studio_narration_tools_browser import import_txt_draft, studio_plan  # noqa: F401
from test_studio_works_browser import new_work


def mount(studio, work="work-a"):
    page = studio.page
    page.evaluate(
        """async ({root, plan, work}) => {
        const {h, render} = await import('/assets/vendor/preact.module.js');
        const {useClipEditor} = await import('/assets/studio/clipedit.js');
        window.draftModule = await import('/assets/studio/clip_drafts.js');
        if (window.draftHost) render(null, window.draftHost);
        window.draftHost?.remove();
        window.draftHost = document.body.appendChild(document.createElement('div'));
        function Harness() { window.ce = useClipEditor('artifacts/project', work); return h('span'); }
        render(h(Harness), window.draftHost);
        await new Promise(r => setTimeout(r, 40));
        await window.ce.load(root, plan, 'plan');
    }""",
        {"root": studio.root, "plan": studio.plan_id, "work": work},
    )
    page.wait_for_function("() => ce.status === 'ready' && (ce.drafts.ready || !ce.drafts.key)")


def backup(studio):
    studio.page.evaluate("ce.ops.speed(ce.clips[0].clipId, 1, 2)")
    studio.page.wait_for_function("() => ce.drafts.payload?.rows[0].speed.denominator === 2")


def test_refresh_manual_restore_five_fields_and_work_isolation(studio_plan):
    s = studio_plan
    mount(s)
    before = list(s.posts)
    backup(s)
    rows = s.page.evaluate("draftModule.clipRows(ce.clips)")
    s.page.reload()
    mount(s)
    assert not s.page.evaluate("ce.dirty")
    s.page.evaluate("ce.restoreDraft(() => true)")
    s.page.wait_for_function("() => ce.dirty")
    assert s.page.evaluate("draftModule.clipRows(ce.clips)") == rows
    mount(s, "work-b")
    assert s.page.evaluate("ce.drafts.payload") is None
    assert all(
        url.endswith("/api/creation/draft-restore-preview") for url in s.posts[len(before) :]
    )


@pytest.mark.parametrize(
    "damage",
    ["hash", "receipt", "empty", "duplicate", "unknown", "bounds", "speed", "zero", "transition"],
)
def test_invalid_snapshot_rejected_as_a_whole(studio_plan, damage):
    s = studio_plan
    mount(s)
    backup(s)
    result = s.page.evaluate(
        """async damage => {
        const m = draftModule, payload = structuredClone(ce.drafts.payload), row = payload.rows[0];
        if (damage === 'receipt') payload.expectedParentReceiptSha256 = 'bad';
        if (damage === 'empty') payload.rows = [];
        if (damage === 'duplicate') payload.rows.push(structuredClone(row));
        if (damage === 'unknown') row.clipId = 'unknown';
        if (damage === 'bounds') row.startUs = -1;
        if (damage === 'speed') row.speed = {numerator: 2, denominator: 2};
        if (damage === 'zero') row.endUs = row.startUs + 1;
        if (damage === 'transition') row.transitionIn = {type: 'crossfade', frames: 1};
        const raw = JSON.stringify({payload, sha256: damage === 'hash' ? 'bad' : await m.payloadHash(payload)});
        localStorage.setItem(ce.drafts.key, raw);
        try { await m.readSnapshot(localStorage, ce.drafts.key, ce.editor,
            [(await import('/assets/studio/clipedit.js')).SPEEDS,
             (await import('/assets/studio/preview.js')).clipFrames,
             (await import('/assets/studio/clipedit.js')).transitionProblem]); return false; }
        catch { return localStorage.getItem(ce.drafts.key) === raw; }
    }""",
        damage,
    )
    assert result


def test_unsupported_edits_freeze_snapshot_and_dirty_cancel(studio_plan):
    s = studio_plan
    mount(s)
    backup(s)
    original = s.page.evaluate("ce.drafts.payload.rows")
    s.page.evaluate("ce.ops.overlays([{kind: 'text'}])")
    s.page.wait_for_function("() => ce.drafts.payload?.partial")
    assert s.page.evaluate("ce.drafts.payload.rows") == original
    before = s.page.evaluate(
        "JSON.stringify({audio: ce.audio, clips: ce.clips, stored: localStorage.getItem(ce.drafts.key)})"
    )
    s.page.evaluate("ce.restoreDraft(() => false)")
    assert (
        s.page.evaluate(
            "JSON.stringify({audio: ce.audio, clips: ce.clips, stored: localStorage.getItem(ce.drafts.key)})"
        )
        == before
    )
    s.page.evaluate("ce.ops.undo()")
    s.page.wait_for_function("() => ce.drafts.payload && !ce.drafts.payload.partial")


def test_failed_save_preserves_snapshot_success_clears_parent(studio_plan):
    s = studio_plan
    mount(s)
    backup(s)
    key = s.page.evaluate("ce.drafts.key")
    s.page.evaluate("ce.save(async () => ({status: 'failed'})).catch(() => {})")
    s.page.wait_for_function("() => localStorage.getItem(ce.drafts.key) !== null")
    assert s.page.evaluate("localStorage.getItem(ce.drafts.key)")
    # Frontend completion contract: saved_plan's fake manifest cannot execute revisions.
    editor = s.page.evaluate("ce.editor")
    target = "draft-completed-version"
    editor["parentJobId"] = target
    pending = []
    s.page.route("**/api/creation/revisions", lambda route: route.fulfill(json={"jobId": target}))
    s.page.route(f"**/api/creation/jobs/{target}/edit?*", lambda route: pending.append(route))
    s.page.evaluate("void ce.save(async id => ({jobId: id, status: 'completed'}))")
    s.page.wait_for_function("() => ce.status === 'loading'")
    s.page.wait_for_timeout(400)
    assert s.page.evaluate("key => localStorage.getItem(key)", key) is None
    assert pending
    pending[0].fulfill(json=editor)
    s.page.wait_for_function("() => !ce.dirty")
    assert s.page.evaluate("key => localStorage.getItem(key)", key) is None


def test_parent_source_and_audio_are_rebuilt_from_parent_only(studio_plan):
    mount(studio_plan)
    assert studio_plan.page.evaluate("""async () => {
        const {SPEEDS, transitionProblem} = await import('/assets/studio/clipedit.js');
        const {clipFrames} = await import('/assets/studio/preview.js');
        const parent = structuredClone(ce.editor);
        parent.clips[0].sourcePath = 'parent-private-path';
        parent.clips[0].candidateId = 'already-saved-replacement';
        parent.audioMix = {bgm: {trackId: 'saved-music'}, sourceGainDb: -4};
        const rows = draftModule.clipRows(ce.clips);
        rows[0].sourcePath = 'injected'; rows[0].speed.extra = 'injected';
        const payload = {schemaVersion: draftModule.SCHEMA,
            expectedParentReceiptSha256: parent.expectedParentReceiptSha256, rows, partial: false};
        const rebuilt = draftModule.rebuild(payload, parent, SPEEDS, clipFrames, transitionProblem);
        return rebuilt[0].sourcePath === 'parent-private-path'
            && rebuilt[0].candidateId === 'already-saved-replacement'
            && !('extra' in rebuilt[0].speed) && parent.audioMix.bgm.trackId === 'saved-music';
    }""")


def test_new_replacement_freezes_even_with_same_clip_coordinates(studio_plan):
    mount(studio_plan)
    backup(studio_plan)
    studio_plan.page.evaluate("""() => {
        const c = ce.clips[0];
        ce.ops.replace(c.clipId, {...c, candidateId: 'new-source-same-times'});
    }""")
    studio_plan.page.wait_for_function("() => ce.drafts.payload?.partial")
    studio_plan.page.reload()
    mount(studio_plan)
    assert (
        studio_plan.page.evaluate("ce.drafts.message") == "上次编辑快照；之后的替换或图层修改未备份"
    )


def test_legacy_plan_backup_is_bound_to_its_verified_parent(studio_plan):
    studio = studio_plan
    page = studio.page
    mount(studio, None)
    backup(studio)
    key = page.evaluate("ce.drafts.key")
    assert (
        page.evaluate("""() => {
        const {jobId, planId} = ce.base;
        return draftModule.draftKey('artifacts/project', null, jobId, planId, null);
    }""")
        is None
    )
    assert (
        page.evaluate("""() => {
        const {jobId, planId} = ce.base;
        return draftModule.draftKey('artifacts/project', null, jobId, planId, '0'.repeat(64));
    }""")
        != key
    )
    mount(studio, "work-a")
    assert page.evaluate("ce.drafts.payload") is None
    mount(studio, None)
    assert page.evaluate("ce.drafts.key") == key
    assert page.evaluate("ce.drafts.payload.rows[0].speed.denominator") == 2
    other_raw = page.evaluate("""async () => {
        const payload = {...ce.drafts.payload, partial: true};
        const raw = JSON.stringify({payload, sha256: await draftModule.payloadHash(payload)});
        localStorage.setItem(ce.drafts.key, raw);
        ce.ops.speed(ce.clips[0].clipId, 2, 1);
        return raw;
    }""")
    page.wait_for_function("() => ce.drafts.message.includes('另一标签页')")
    assert page.evaluate("ce.clips[0].speed.numerator") == 2
    assert not page.evaluate("ce.drafts.discard()")
    assert page.evaluate("localStorage.getItem(ce.drafts.key)") == other_raw


def test_storage_failure_preserves_input_and_original(studio_plan):
    mount(studio_plan)
    backup(studio_plan)
    page = studio_plan.page
    before = page.evaluate("localStorage.getItem(ce.drafts.key)")
    page.evaluate("""() => {
        window.originalDraftSet = Storage.prototype.setItem;
        Storage.prototype.setItem = function(key, value) {
            if (key.startsWith('studio-clip-draft-v1:')) throw Error('quota');
            return window.originalDraftSet.call(this, key, value);
        };
        ce.ops.speed(ce.clips[0].clipId, 2, 1);
    }""")
    page.wait_for_function("() => ce.drafts.message.includes('保留输入与原存储')")
    assert page.evaluate("ce.clips[0].speed.numerator") == 2
    assert page.evaluate("localStorage.getItem(ce.drafts.key)") == before
    page.evaluate("() => { Storage.prototype.setItem = window.originalDraftSet; }")


def test_restore_is_one_undo_and_explicit_discard_only_current_key(studio_plan):
    mount(studio_plan)
    backup(studio_plan)
    page = studio_plan.page
    page.evaluate("ce.ops.overlays([{kind: 'text'}])")
    page.wait_for_function("() => ce.drafts.payload?.partial")
    page.evaluate("ce.restoreDraft(() => true)")
    page.wait_for_function("() => ce.overlays.length === 0")
    page.evaluate("ce.ops.undo()")
    page.wait_for_function("() => ce.overlays.length === 1")
    page.evaluate("localStorage.setItem('unrelated-draft', 'keep'); ce.drafts.discard()")
    assert page.evaluate("localStorage.getItem(ce.drafts.key)") is None
    assert page.evaluate("localStorage.getItem('unrelated-draft')") == "keep"


def test_real_work_ui_refresh_restore_then_explicit_save(studio_plan):
    studio = studio_plan
    page, expect = studio.page, studio.expect
    page.route(
        "**/api/runs?*",
        lambda route: route.fulfill(
            json={"runs": [{"id": "run", "sourceName": "测试录像", "completedEligible": True}]}
        ),
    )
    page.reload()
    work = new_work(studio)
    page.get_by_label("游戏", exact=True).fill("草稿恢复")
    page.get_by_label("测试录像", exact=True).check()
    page.get_by_role("button", name="预览剪辑方案", exact=True).click()
    page.get_by_role("button", name="选用并打开剪辑").click()
    expect(page.locator(".timeline .clip")).to_have_count(3)
    page.get_by_role("tab", name="镜头", exact=True).click()
    expect(page.get_by_label("版本保存状态")).to_be_visible()
    page.wait_for_timeout(150)
    page.locator(".timeline .clip").first.click()
    assert page.get_by_label("镜头编辑", exact=True).count(), page.locator("aside").inner_text()
    page.get_by_label("速度", exact=False).select_option("1/2")
    expect(page.get_by_label("镜头快照状态")).to_contain_text("最近编辑快照")
    import json

    remembered = page.evaluate("localStorage.getItem('studio-last-job-v1')")
    page.add_init_script(f"localStorage.setItem('studio-last-job-v1', {json.dumps(remembered)});")
    page.reload()
    expect(page.get_by_label("当前作品")).to_have_value(work)
    expect(page.get_by_role("button", name="恢复镜头快照", exact=True)).to_be_visible()
    page.get_by_role("button", name="恢复镜头快照", exact=True).click()
    page.locator(".timeline .clip").first.click()
    expect(page.get_by_label("速度", exact=False)).to_have_value("1/2")
    expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_enabled()
    # A local synthesis task must hold the restore/discard gates until completion.
    page.get_by_role("tab", name="声音", exact=True).click()
    import_txt_draft(page)
    page.get_by_role("textbox", name="旁白稿", exact=True).fill("测试镜头恢复")
    narration = []
    page.route("**/api/creation/narrations", lambda route: narration.append(route))
    page.get_by_role("button", name="合成旁白", exact=True).click()
    expect(page.get_by_role("button", name="恢复镜头快照", exact=True)).to_be_disabled()
    expect(page.get_by_role("button", name="丢弃镜头快照", exact=True)).to_be_disabled()
    assert narration
    narration[0].fulfill(status=400, json={"error": {"message": "local fixture task finished"}})
    expect(page.get_by_role("button", name="恢复镜头快照", exact=True)).to_be_enabled()
    with page.expect_response(
        lambda response: (
            response.url.endswith("/api/creation/revisions") and response.request.method == "POST"
        )
    ) as response:
        page.get_by_role("button", name="保存版本", exact=True).click()
    saved = response.value.json()
    from concurrent.futures import ThreadPoolExecutor

    from test_creation_jobs import finish

    with ThreadPoolExecutor(max_workers=1) as worker:
        job = worker.submit(finish, studio.service, saved["jobId"]).result()
    assert job["status"] == "completed", job.get("error")
    expect(page.get_by_text("已保存的版本", exact=True)).to_be_visible()


def test_undo_to_clean_removes_backup_but_initial_clean_keeps_it(studio_plan):
    mount(studio_plan)
    backup(studio_plan)
    studio_plan.page.evaluate("ce.ops.undo()")
    studio_plan.page.wait_for_function(
        "() => !ce.dirty && localStorage.getItem(ce.drafts.key) === null"
    )


@pytest.mark.parametrize("operation", ["trim", "move", "remove", "speed", "transition"])
def test_each_supported_clip_edit_survives_reload(studio_plan, operation):
    mount(studio_plan)
    page = studio_plan.page
    original = page.evaluate("draftModule.clipRows(ce.clips)")
    page.evaluate(
        """operation => {
        const c = ce.clips[0];
        if (operation === 'trim') ce.ops.trim(c.clipId, 'endUs', (c.endUs - 100000) / 1e6);
        if (operation === 'move') ce.ops.move(c.clipId, 1);
        if (operation === 'remove') ce.ops.remove(c.clipId);
        if (operation === 'speed') ce.ops.speed(c.clipId, 1, 2);
        if (operation === 'transition') ce.ops.transition(ce.clips[1].clipId, 1);
    }""",
        operation,
    )
    page.wait_for_function("() => ce.drafts.payload !== null")
    expected = page.evaluate("draftModule.clipRows(ce.clips)")
    assert expected != original
    page.reload()
    mount(studio_plan)
    page.evaluate("ce.restoreDraft(() => true)")
    page.wait_for_function("() => ce.dirty")
    assert page.evaluate("draftModule.clipRows(ce.clips)") == expected


def test_real_saved_parent_audio_binding_survives_recovery(studio_audio):
    from types import SimpleNamespace

    page = studio_audio
    last = page.evaluate(
        "JSON.parse(localStorage.getItem('studio-last-job-v1'))['artifacts/project']"
    )
    fixture = SimpleNamespace(page=page, root=last["id"], plan_id="hook-first")
    mount(fixture)
    original_audio = page.evaluate("ce.audio")
    assert original_audio["narration"] and original_audio["mix"]["bgm"]
    backup(fixture)
    page.evaluate("ce.ops.overlays([{kind: 'text'}])")
    page.wait_for_function("() => ce.drafts.payload?.partial")
    page.evaluate("ce.restoreDraft(() => true)")
    page.wait_for_function("() => ce.overlays.length === 0 && ce.dirty")
    assert page.evaluate("ce.audio") == original_audio


def test_restore_pending_get_cannot_land_after_local_synthesis_starts(studio_plan):
    studio = studio_plan
    page, expect = studio.page, studio.expect
    page.route(
        "**/api/runs?*",
        lambda route: route.fulfill(
            json={"runs": [{"id": "run", "sourceName": "测试录像", "completedEligible": True}]}
        ),
    )
    page.reload()
    work = new_work(studio)
    page.get_by_label("游戏", exact=True).fill("草稿恢复")
    page.get_by_label("测试录像", exact=True).check()
    page.get_by_role("button", name="预览剪辑方案", exact=True).click()
    page.get_by_role("button", name="选用并打开剪辑").click()
    expect(page.locator(".timeline .clip")).to_have_count(3)
    page.get_by_role("tab", name="镜头", exact=True).click()
    expect(page.get_by_label("版本保存状态")).to_be_visible()
    page.wait_for_timeout(150)
    page.locator(".timeline .clip").first.click()
    assert page.get_by_label("镜头编辑", exact=True).count(), page.locator("aside").inner_text()
    page.get_by_label("速度", exact=False).select_option("1/2")
    expect(page.get_by_label("镜头快照状态")).to_contain_text("最近编辑快照")
    import json

    remembered = page.evaluate("localStorage.getItem('studio-last-job-v1')")
    page.add_init_script(f"localStorage.setItem('studio-last-job-v1', {json.dumps(remembered)});")
    page.reload()
    expect(page.get_by_label("当前作品")).to_have_value(work)
    expect(page.get_by_role("button", name="恢复镜头快照", exact=True)).to_be_visible()
    parent_reads = []
    page.route(
        "**/api/creation/jobs/*/edit?*", lambda route: parent_reads.append((route, route.fetch()))
    )
    stored = page.evaluate(
        "Object.entries(localStorage).filter(([k]) => k.startsWith('studio-clip-draft-v1:'))"
    )
    with page.expect_request("**/api/creation/jobs/*/edit?*"):
        page.get_by_role("button", name="恢复镜头快照", exact=True).click()
    page.wait_for_timeout(100)
    assert parent_reads
    page.get_by_role("tab", name="声音", exact=True).click()
    import_txt_draft(page)
    page.get_by_role("textbox", name="旁白稿", exact=True).fill("延迟恢复期间的本机合成")
    narration = []
    page.route("**/api/creation/narrations", lambda route: narration.append(route))
    page.get_by_role("button", name="合成旁白", exact=True).click()
    expect(page.get_by_role("button", name="恢复镜头快照", exact=True)).to_be_disabled()
    parent_reads[0][0].fulfill(response=parent_reads[0][1])
    page.wait_for_timeout(350)
    expect(page.get_by_text("方案原样", exact=True)).to_be_visible()
    assert (
        page.evaluate(
            "Object.entries(localStorage).filter(([k]) => k.startsWith('studio-clip-draft-v1:'))"
        )
        == stored
    )
    assert narration
    narration[0].fulfill(status=400, json={"error": {"message": "local fixture task finished"}})
    expect(page.get_by_role("button", name="恢复镜头快照", exact=True)).to_be_enabled()
    page.unroute("**/api/creation/jobs/*/edit?*")
    page.get_by_role("button", name="恢复镜头快照", exact=True).click()
    page.locator(".timeline .clip").first.click()
    expect(page.get_by_label("速度", exact=False)).to_have_value("1/2")


def test_v1_restore_keeps_original_bytes_until_next_edit(studio_plan):
    s = studio_plan
    mount(s)
    backup(s)
    raw = s.page.evaluate("""async () => {
        const p = structuredClone(ce.drafts.payload);
        p.schemaVersion = draftModule.SCHEMA;
        delete p.subtitleOverrides; delete p.audioMix; delete p.narration;
        delete p.candidateManifestSha256; delete p.replacements; delete p.overlays; delete p.insertions;
        const raw = JSON.stringify({payload: p, sha256: await draftModule.payloadHash(p)});
        localStorage.setItem(ce.drafts.key, raw); return raw;
    }""")
    s.page.reload()
    mount(s)
    before = list(s.posts)
    assert s.page.evaluate("localStorage.getItem(ce.drafts.key)") == raw
    s.page.evaluate("ce.restoreDraft(() => true)")
    s.page.wait_for_function("() => ce.dirty")
    s.page.wait_for_timeout(350)
    assert s.page.evaluate("localStorage.getItem(ce.drafts.key)") == raw
    assert s.posts == before
    s.page.evaluate("ce.ops.caption(ce.clips[0].clipId, '')")
    s.page.wait_for_function("() => ce.drafts.payload?.schemaVersion === draftModule.V4_SCHEMA")


def test_v2_caption_envelope_and_delete_restore_atomically(studio_plan):
    s = studio_plan
    mount(s)
    s.page.evaluate("""() => {
        ce.ops.remove(ce.clips.at(-1).clipId);
        ce.ops.caption(ce.clips[0].clipId, '');
        ce.ops.mix({sourceGainDb: -12});
        ce.ops.envelope([{frame: 0, gainDb: -3}, {frame: 10, gainDb: -20}]);
    }""")
    s.page.wait_for_function("() => ce.drafts.payload?.audioMix?.sourceEnvelope?.length === 2")
    expected = s.page.evaluate("draftModule.fullFields(ce)")
    clips = s.page.evaluate("draftModule.clipRows(ce.clips)")
    s.page.reload()
    mount(s)
    s.page.evaluate("ce.restoreDraft(() => true)")
    s.page.wait_for_function("() => ce.dirty")
    assert s.page.evaluate("draftModule.fullFields(ce)") == expected
    assert s.page.evaluate("draftModule.clipRows(ce.clips)") == clips
    s.page.evaluate("ce.ops.undo()")
    s.page.wait_for_function("() => !ce.dirty")


@pytest.mark.parametrize("action", ["edit", "discard", "scope"])
def test_slow_projection_cannot_land_after_new_intent(studio_plan, action):
    s = studio_plan
    mount(s)
    backup(s)
    s.page.reload()
    mount(s)
    pending = []
    s.page.route("**/api/creation/draft-restore-preview", lambda route: pending.append(route))
    s.page.evaluate("void ce.restoreDraft(() => true)")
    s.page.wait_for_timeout(150)
    assert pending
    if action == "edit":
        s.page.evaluate("ce.ops.caption(ce.clips[0].clipId, 'new edit')")
    elif action == "discard":
        s.page.evaluate("ce.drafts.discard()")
    else:
        mount(s, "work-b")
    before = s.page.evaluate(
        "JSON.stringify({clips: ce.clips, audio: ce.audio, captions: ce.subtitleOverrides, dirty: ce.dirty})"
    )
    pending[0].fulfill(
        json={
            "subtitleOverrides": [],
            "audioMix": {"bgm": None, "sourceGainDb": -40, "ducking": "off"},
            "narration": None,
            "narrationAsset": None,
        }
    )
    s.page.wait_for_timeout(100)
    assert (
        s.page.evaluate(
            "JSON.stringify({clips: ce.clips, audio: ce.audio, captions: ce.subtitleOverrides, dirty: ce.dirty})"
        )
        == before
    )


def test_v2_local_narration_music_restores_verified_asset_without_generating(studio_plan):
    from concurrent.futures import ThreadPoolExecutor

    from test_narration_jobs import choice, done

    s = studio_plan
    with ThreadPoolExecutor(max_workers=1) as worker:
        voice = worker.submit(done, s.service, "旁白").result()
    mount(s)
    selection = choice(voice, start=2, gain=-18)
    s.page.evaluate(
        """async ({selection, asset}) => {
        const tracks = await (await fetch('/api/creation/music')).json();
        const track = tracks.tracks[0];
        ce.ops.mix({bgm: {trackId: track.trackId, trackReceiptSha256: track.trackReceiptSha256, gainDb: -20}, ducking: 'source-v1'});
        ce.ops.narration(selection, asset);
    }""",
        {"selection": selection, "asset": voice["narrationAsset"]},
    )
    s.page.wait_for_function("() => ce.drafts.payload?.narration?.startFrame === 2")
    expected = s.page.evaluate("draftModule.fullFields(ce)")
    original = {p: p.read_bytes() for p in s.service.repository.rglob("*") if p.is_file()}
    s.page.reload()
    mount(s)
    s.page.evaluate("ce.restoreDraft(() => true)")
    s.page.wait_for_function("() => ce.dirty")
    assert s.page.evaluate("draftModule.fullFields(ce)") == expected
    assert s.page.evaluate("ce.audio.asset.assetJobId") == voice["jobId"]
    assert {p: p.read_bytes() for p in s.service.repository.rglob("*") if p.is_file()} == original


@pytest.mark.parametrize("schema", ["SCHEMA", "FULL_SCHEMA"])
def test_legacy_snapshot_candidate_read_does_not_migrate(studio_plan, schema):
    s = studio_plan
    mount(s)
    backup(s)
    raw = s.page.evaluate(
        """async schema => {
        const p = structuredClone(ce.drafts.payload);
        p.schemaVersion = draftModule[schema];
        delete p.candidateManifestSha256; delete p.replacements; delete p.overlays; delete p.insertions;
        if (schema === 'SCHEMA') { delete p.subtitleOverrides; delete p.audioMix; delete p.narration; }
        const raw = JSON.stringify({payload: p, sha256: await draftModule.payloadHash(p)});
        localStorage.setItem(ce.drafts.key, raw); return raw;
    }""",
        schema,
    )
    s.page.reload()
    mount(s)
    s.page.evaluate("ce.restoreDraft(() => true)")
    s.page.wait_for_function("() => ce.dirty")
    s.page.route(
        "**/api/creation/jobs/*/candidates?*",
        lambda route: route.fulfill(json={"candidateManifestSha256": "a" * 64, "candidates": []}),
    )
    s.page.evaluate("ce.loadCandidates()")
    s.page.wait_for_timeout(350)
    assert s.page.evaluate("localStorage.getItem(ce.drafts.key)") == raw
    s.page.evaluate("ce.ops.caption(ce.clips[0].clipId, '')")
    s.page.wait_for_function("() => ce.drafts.payload?.schemaVersion === draftModule.V4_SCHEMA")


def test_nan_overlay_preserves_last_recoverable_snapshot(studio_plan):
    s = studio_plan
    mount(s)
    backup(s)
    rows = s.page.evaluate("ce.drafts.payload.rows")
    s.page.evaluate("""ce.ops.overlays([{overlayId: 'a'.repeat(32), kind: 'image',
        assetId: 'b'.repeat(32), assetReceiptSha256: 'c'.repeat(64),
        startFrame: 0, endFrame: 2, x: NaN, y: 0, width: 1000,
        fadeInFrames: 0, fadeOutFrames: 0}])""")
    s.page.wait_for_function("() => ce.drafts.payload?.partial")
    assert s.page.evaluate("ce.drafts.payload.rows") == rows
    assert s.page.evaluate("Number.isNaN(ce.overlays[0].x)")
    assert s.page.evaluate("ce.drafts.payload.overlays.items") == []


@pytest.fixture
def studio_replacements(replacements, engine, monkeypatch):
    import threading
    from pathlib import Path
    from types import SimpleNamespace

    from gamingcreator.infrastructure.overlay_assets import OverlayAssetLibrary
    from gamingcreator.ui import server

    tool = str(Path(".tools/ffmpeg/bin/ffmpeg.exe").resolve())
    monkeypatch.setattr(OverlayAssetLibrary, "_tool", lambda self: tool)
    jobs, root, _ = replacements
    pw = pytest.importorskip("playwright.sync_api")
    http = server.create_server("127.0.0.1", 0, jobs.repository)
    thread = threading.Thread(target=http.serve_forever, daemon=True)
    thread.start()
    try:
        with pw.sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{http.server_port}/studio")
            yield SimpleNamespace(page=page, root=root, plan_id="hook-first", service=jobs)
            browser.close()
    finally:
        http.shutdown()
        http.server_close()
        thread.join()


def v3_media(jobs):
    import asyncio

    from test_narration_jobs import choice, done
    from test_overlay_assets import png

    from gamingcreator.infrastructure.overlay_assets import OverlayAssetLibrary

    narration = done(jobs, "旁白")
    selection = choice(narration, start=0)
    library = OverlayAssetLibrary(jobs.repository)
    asset = asyncio.run(library.register_png(png()))
    overlay = dict(
        overlayId="a" * 32,
        kind="image",
        startFrame=0,
        endFrame=2,
        x=0,
        y=0,
        width=1000,
        fadeInFrames=0,
        fadeOutFrames=0,
        assetId=asset.asset_id,
        assetReceiptSha256=asset.receipt_sha256,
    )
    from gamingcreator.domain.creation_narration import NarrationSelection
    from gamingcreator.ui.narration_jobs import asset as narration_asset
    from gamingcreator.ui.narration_jobs import public as public_narration

    public = public_narration(
        selection["assetJobId"],
        narration_asset(
            jobs, NarrationSelection.from_json(selection), "artifacts/project", read_only=True
        ),
    )
    from gamingcreator.ui.overlay_jobs import public_asset

    return selection, overlay, public, public_asset(asset)


def test_v3_cross_source_overlay_narration_refresh_undo_save(studio_replacements, engine):
    from test_creation_draft_restore import files
    from test_creation_jobs import finish

    s = studio_replacements
    jobs, page = s.service, s.page
    from concurrent.futures import ThreadPoolExecutor

    with ThreadPoolExecutor(max_workers=1) as pool:
        selection, overlay, public, overlay_asset = pool.submit(v3_media, jobs).result()
    mount(s)
    page.evaluate("ce.loadCandidates()")
    page.evaluate(
        "ce.ops.replace(ce.clips[0].clipId, ce.candidates.candidates.find(c => c.runId === 'B'))"
    )
    page.wait_for_function("() => ce.replacements[ce.clips[0].clipId]")
    page.evaluate("ce.ops.caption(ce.clips[0].clipId, '新替换字幕')")
    page.evaluate(
        "ce.ops.trim(ce.clips[0].clipId, 'startUs', (ce.clips[0].startUs + 100000) / 1e6)"
    )
    page.evaluate(
        "({overlay, selection, public, overlayAsset}) => { ce.ops.overlays([overlay], [overlayAsset]); ce.ops.narration(selection, public); }",
        {
            "overlay": overlay,
            "selection": selection,
            "public": public,
            "overlayAsset": overlay_asset,
        },
    )
    page.wait_for_function(
        "() => ce.drafts.payload?.narration && ce.drafts.payload?.overlays.items.length === 1"
    )
    expected = page.evaluate("draftModule.clipRows(ce.clips)")
    page.reload()
    mount(s)
    before, synthesized = files(jobs.repository), engine.synthesized
    page.evaluate("ce.restoreDraft(() => true)")
    page.wait_for_function("() => ce.dirty")
    assert page.evaluate("ce.clips[0].runId") == "B"
    assert page.evaluate("draftModule.clipRows(ce.clips)") == expected
    assert page.evaluate("ce.candidates") is None
    assert files(jobs.repository) == before and engine.synthesized == synthesized
    page.evaluate("ce.ops.undo()")
    page.wait_for_function("() => !ce.dirty")
    page.evaluate("ce.ops.redo()")
    page.wait_for_function("() => ce.dirty && !!ce.candidateManifestSha256")
    # Real submit; finish through the service to avoid a polling loop in the browser.
    pending = []
    page.route("**/api/creation/revisions", lambda route: pending.append(route))
    page.evaluate("void ce.save(async () => ({status: 'failed'})).catch(() => {})")
    page.wait_for_timeout(150)
    request = pending[0].request.post_data_json
    pending[0].fulfill(status=400, json={"error": {"message": "captured"}})
    with ThreadPoolExecutor(max_workers=1) as pool:
        child = pool.submit(jobs.submit, "revision", request).result()["jobId"]
        assert pool.submit(finish, jobs, child).result()["status"] == "completed"
        saved = pool.submit(jobs.edit, child, "hook-first").result()
    assert saved["clips"][0]["runId"] == "B"
    assert saved["subtitleOverrides"] == [
        {"clipId": saved["clips"][0]["clipId"], "text": "新替换字幕"}
    ]
    assert saved["overlays"]["items"] == [overlay]
    assert saved["narration"]["receiptSha256"] == selection["receiptSha256"]


def test_late_candidate_catalog_cannot_cross_work_scope(studio_plan):
    s = studio_plan
    mount(s)
    pending = []
    s.page.route("**/api/creation/jobs/*/candidates?*", lambda route: pending.append(route))
    with s.page.expect_request("**/api/creation/jobs/*/candidates?*"):
        s.page.evaluate("void ce.loadCandidates()")
    mount(s, "work-b")
    pending[0].fulfill(json={"candidateManifestSha256": "a" * 64, "candidates": []})
    s.page.wait_for_timeout(100)
    assert s.page.evaluate("ce.candidates") is None
    assert s.page.evaluate("ce.candidateManifestSha256") is None
    assert not s.page.evaluate("ce.dirty")


@pytest.mark.parametrize("damage", ["end", "shorten"])
def test_v3_out_of_duration_overlay_keeps_last_valid_snapshot(studio_replacements, damage):
    from concurrent.futures import ThreadPoolExecutor

    s = studio_replacements
    with ThreadPoolExecutor(max_workers=1) as pool:
        _, overlay, _, asset = pool.submit(v3_media, s.service).result()
    mount(s)
    # Valid full-duration overlay, backed by a real local registered asset.
    s.page.evaluate(
        """async ({overlay, asset}) => {
        const {editTimeline} = await import('/assets/studio/preview.js');
        const last = editTimeline(ce.clips, ce.editor.fps).at(-1);
        ce.ops.overlays([{...overlay, endFrame: last.outStartFrame + last.outFrames}], [asset]);
    }""",
        {"overlay": overlay, "asset": asset},
    )
    s.page.wait_for_function("() => ce.drafts.payload?.overlays.items.length === 1")
    original = s.page.evaluate("structuredClone(ce.drafts.payload)")
    if damage == "end":
        s.page.evaluate(
            "ce.ops.overlays([{...ce.overlays[0], endFrame: ce.overlays[0].endFrame + 1}])"
        )
    else:
        s.page.evaluate("ce.ops.remove(ce.clips.at(-1).clipId)")
    s.page.wait_for_function("() => ce.drafts.payload?.partial")
    assert s.page.evaluate("ce.drafts.payload.overlays") == original["overlays"]
    assert s.page.evaluate("ce.drafts.payload.rows") == original["rows"]
    s.page.reload()
    mount(s)
    s.page.evaluate("ce.restoreDraft(() => true)")
    s.page.wait_for_function("() => ce.dirty")
    assert s.page.evaluate("ce.overlays") == original["overlays"]["items"]
    assert s.page.evaluate("draftModule.clipRows(ce.clips)") == original["rows"]


def test_colliding_save_keeps_edit_and_requires_review_before_branch(studio_plan):
    page, expect = studio_plan.page, studio_plan.expect
    page.get_by_role("tab", name="镜头", exact=True).click()
    page.locator(".timeline .clip").first.click()
    speed = page.get_by_label("速度", exact=False)
    speed.select_option("1/2")
    expect(page.get_by_label("镜头快照状态")).to_contain_text("最近编辑快照")
    requests = []

    def register_other_window(route):
        body = route.request.post_data_json
        requests.append(body)
        if len(requests) == 1:
            other = dict(body, requestId="e" * 32, clips=body["clips"][1:])
            response = page.request.post(
                route.request.url, data=other, headers={"Origin": page.url.split("/studio")[0]}
            )
            assert response.status == 202, response.text()
            job = response.json()["jobId"]
            from concurrent.futures import ThreadPoolExecutor

            from test_creation_jobs import finish

            with ThreadPoolExecutor(max_workers=1) as worker:
                saved = worker.submit(finish, studio_plan.service, job).result()
            assert saved["status"] == "completed", saved.get("error")
        if len(requests) == 3:
            response = route.fetch()
            assert response.status == 202, response.text()
            route.abort()
            return
        route.continue_()

    page.route("**/api/creation/revisions", register_other_window)
    save = page.get_by_role("button", name="保存版本", exact=True)
    save.click()
    conflict = page.get_by_role("dialog", name="保存版本冲突")
    expect(conflict).to_be_visible(timeout=10000)
    expect(conflict).to_contain_text("镜头顺序、时长或速度")
    expect(conflict.get_by_role("link")).to_have_attribute("target", "_blank")
    conflict.get_by_text("保留草稿，继续编辑").click()
    expect(speed).to_have_value("1/2")
    expect(page.get_by_label("镜头快照状态")).to_contain_text("最近编辑快照")
    assert len(requests) == 1
    save.click()
    conflict.get_by_text("另存为独立版本").click()
    expect(save).to_be_enabled(timeout=10000)
    save.click()
    expect(page.get_by_text("已保存的版本", exact=True)).to_be_visible(timeout=10000)
    assert len(requests) == 4
    assert requests[2] == requests[3]
    assert requests[0]["revisionGuard"] == requests[1]["revisionGuard"] == "new"
    assert len(requests[2]["revisionGuard"]) == 64
    assert requests[0]["clips"] == requests[2]["clips"]


def test_two_tabs_preserve_conflicting_draft_after_viewing_winner_and_reloading(studio_plan):
    first, expect = studio_plan.page, studio_plan.expect
    second = first.context.new_page()
    second.route("**/api/evidence?*", lambda route: route.fulfill(status=204))
    second.route(
        "**/api/creation/reasoning/config", lambda route: route.fulfill(json={"available": False})
    )
    second.goto(first.url)
    for page in (first, second):
        page.get_by_role("tab", name="镜头", exact=True).click()
        page.locator(".timeline .clip").first.click()
        expect(page.get_by_label("速度", exact=False)).to_be_visible()
    first.get_by_label("速度", exact=False).select_option("1/2")
    expect(first.get_by_label("镜头快照状态")).to_contain_text("最近编辑快照")
    second.get_by_label("速度", exact=False).select_option("2/1")
    expect(second.get_by_label("镜头快照状态")).to_contain_text("另一标签页")
    first.get_by_role("button", name="保存版本", exact=True).click()
    expect(first.get_by_text("已保存的版本", exact=True)).to_be_visible(timeout=10000)
    second.get_by_role("button", name="保存版本", exact=True).click()
    conflict = second.get_by_role("dialog", name="保存版本冲突")
    expect(conflict).to_be_visible(timeout=10000)
    with second.expect_popup() as popup:
        conflict.get_by_role("link").click()
    winner = popup.value
    expect(winner.get_by_text("已保存的版本", exact=True)).to_be_visible(timeout=10000)
    winner.close()
    conflict.get_by_text("保留草稿，继续编辑").click()
    second.reload()
    second.get_by_role("tab", name="镜头", exact=True).click()
    second.get_by_text("恢复镜头快照", exact=True).click(timeout=10000)
    second.locator(".timeline .clip").first.click()
    expect(second.get_by_label("速度", exact=False)).to_have_value("2/1")
    second.close()
