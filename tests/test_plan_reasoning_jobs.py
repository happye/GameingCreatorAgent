"""Real job registration/receipts with fake text transport; no cloud calls."""

import asyncio
import json
from dataclasses import replace
from decimal import Decimal
from hashlib import sha256
from types import SimpleNamespace

import pytest
from test_creation_jobs import finish, request, service  # noqa: F401
from test_creation_reasoning_service import Transport, context  # noqa: F401
from test_plan_proposals import output, timelines

from gamingcreator.application.edit_decision import select_edit_decision
from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004
from gamingcreator.application.rendering import validate_render_plan
from gamingcreator.cli.creation import execute_plan_creation
from gamingcreator.domain.errors import AppError
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.ui.creation_reasoning_http import reasoning_post
from gamingcreator.ui.creation_reasoning_service import CreationReasoningService
from gamingcreator.ui.plan_reasoning_jobs import adoption_request, original_snapshot


@pytest.fixture
def planning(service, monkeypatch):  # noqa: F811
    source = service.repository / "footage/source.mp4"
    source.parent.mkdir()
    source.write_bytes(b"original footage fixture")
    timeline = timelines()[0]
    timeline.run.asset = replace(
        timeline.run.asset, source_path=source, sha256=sha256(source.read_bytes()).hexdigest()
    )

    async def completed(run):
        assert run == "run"
        return timeline

    async def load_run(run):
        return timeline.run

    async def close():
        pass

    async def open_store(*args, **kwargs):
        return SimpleNamespace(load_run=load_run, load_completed_timeline=completed, close=close)

    monkeypatch.setattr(SqliteTimelineStore, "open", open_store)
    req = request()
    req["brief"]["targetDuration"] = 6
    root = service.submit("plan", req)["jobId"]
    assert finish(service, root)["status"] == "completed"
    snapshot, _ = original_snapshot(service, root)
    transport = Transport(output(snapshot, ((3, 1),)))
    reasoning = CreationReasoningService(
        service, price_snapshot=DEEPSEEK_FLASH_20261004, transport=transport
    )
    return SimpleNamespace(
        jobs=service,
        root=root,
        timeline=timeline,
        source=source,
        transport=transport,
        reasoning=reasoning,
    )


def prepared(ctx):
    return reasoning_post(ctx.reasoning, {"action": "prepare_plan", "jobId": ctx.root})


def execute(ctx, prep):
    return asyncio.run(
        ctx.reasoning.execute(
            prep["preparedHash"], prep["snapshotFingerprint"], Decimal(prep["maxCostCny"])
        )
    )


def test_prepare_confirm_adopt_real_jobs_and_render_validation(planning):
    ctx = planning
    prep = prepared(ctx)
    assert prep["purpose"] == "plan" and not ctx.transport.calls
    assert prep["originalRequest"]["brief"]["targetDuration"] == 6
    assert "sourcePath" not in json.dumps(prep)
    (coverage,) = prep["candidateCoverage"]
    assert coverage["eligibleCount"] == coverage["includedCount"] == 3
    assert coverage["omittedCount"] == 0 and not coverage["omittedSamples"]
    assert not coverage["samplesTruncated"]
    assert "candidateCoverage" not in prep["payloadPreview"]["user"]
    result = execute(ctx, prep)
    assert result["status"] == "completed"
    assert len(ctx.transport.calls) == 1
    assert result["planPreview"]["plans"][0]["actualFrames"] == 180
    assert "sourcePath" not in json.dumps(result)
    adopted = reasoning_post(
        ctx.reasoning, {"action": "adopt_plan", "preparedHash": prep["preparedHash"]}
    )
    state = finish(ctx.jobs, adopted["jobId"])
    assert state["kind"] == "plan" and state["status"] == "completed"
    repeated = ctx.reasoning.adopt_plan(prep["preparedHash"])
    assert repeated["jobId"] == adopted["jobId"]
    # A new prepared intent on the adopted job must still charge the same original video.
    next_prepared = ctx.reasoning.prepare_plan(adopted["jobId"])
    assert ctx.reasoning._prepared(next_prepared["preparedHash"])["budgetKey"] == ctx.root
    assert {row.job_id for row in ctx.reasoning._spends()} == {ctx.root}
    assert len(ctx.transport.calls) == 1
    report = ctx.jobs.plan_report(ctx.jobs.directory(adopted["jobId"]))
    assert report["reasoningProvenance"]["promptVersion"] == "plan-reasoning-prompt-v1"
    render = validate_render_plan(
        select_edit_decision(report, "dynamic-1"), report, (ctx.timeline,)
    )
    assert render.frames == 180


@pytest.mark.parametrize("notes", ["", " ", "x" * 1001, 4, "bad\x00", "\ud800"])
def test_campaign_memo_rejects_invalid_input(service, notes):  # noqa: F811
    req = request()
    req["brief"]["contentType"] = "campaign"
    with pytest.raises(AppError, match="活动备忘"):
        service.submit("plan", {**req, "campaignNotes": notes})


def test_campaign_memo_cannot_leak_into_other_modes(service):  # noqa: F811
    with pytest.raises(AppError, match="活动备忘"):
        service.submit("plan", {**request(), "campaignNotes": "仅适用于活动"})


@pytest.mark.parametrize("with_notes", [False, True])
def test_campaign_rule_citations_survive_adoption(planning, monkeypatch, with_notes):
    from gamingcreator.ui import creation_jobs

    ctx = planning
    monkeypatch.setattr(creation_jobs, "execute_plan_creation", execute_plan_creation)
    rule = {
        "schemaVersion": "campaign-submission-rules-v1",
        "fields": {"orientation": {"value": "vertical", "line": 1, "text": "投稿要求竖屏"}},
    }
    req = request()
    req.update(requestId="b" * 32, campaignRules=rule)
    memo = "PRIVATE_CAMPAIGN_MEMO"
    if with_notes:
        req["campaignNotes"] = memo
    req["brief"].update(targetDuration=6, contentType="campaign")
    ctx.root = ctx.jobs.submit("plan", req)["jobId"]
    saved = finish(ctx.jobs, ctx.root)
    assert saved["campaignRules"] == rule
    assert saved.get("campaignNotes") == (memo if with_notes else None)
    snapshot, _ = original_snapshot(ctx.jobs, ctx.root)
    ctx.transport.content = output(snapshot, ((3, 1),))
    prep = prepared(ctx)
    assert execute(ctx, prep)["status"] == "completed"
    forged = adoption_request(req, prep["preparedHash"])
    assert memo not in prep["payloadPreview"]["user"]
    forged.pop("campaignNotes" if with_notes else "campaignRules")
    with pytest.raises((ValueError, AppError)):
        ctx.jobs.submit("plan", forged)
    adopted = ctx.reasoning.adopt_plan(prep["preparedHash"])
    reopened = finish(ctx.jobs, adopted["jobId"])
    assert reopened["campaignRules"] == rule
    assert reopened.get("campaignNotes") == (memo if with_notes else None)
    assert len(ctx.transport.calls) == 1


@pytest.mark.parametrize("fault", ["brief", "events", "ranges", "source", "saved-request"])
def test_changed_inputs_rejected_before_send_or_adopt(planning, fault):
    ctx = planning
    prep = prepared(ctx)
    if fault == "source":
        ctx.source.write_bytes(b"changed footage")
    elif fault == "saved-request":
        path = ctx.jobs.directory(ctx.root) / "request.json"
        stored = ctx.jobs.read(path)
        stored["request"]["brief"]["objective"] = "changed"
        ctx.jobs.save(path, stored)
    else:
        _, original = original_snapshot(ctx.jobs, ctx.root)
        adopted = adoption_request(original, prep["preparedHash"])
        if fault == "brief":
            adopted["brief"] = {**adopted["brief"], "objective": "forged"}
        elif fault == "events":
            adopted["eventIds"] = ["run:forged"]
        else:
            adopted["clipRanges"] = [
                {"runId": "run", "eventId": "run:forged", "startUs": 0, "endUs": 1}
            ]
        execute(ctx, prep)
        with pytest.raises((ValueError, AppError)):
            ctx.jobs.submit("plan", adopted)
        assert len(ctx.transport.calls) == 1
        return
    with pytest.raises((ValueError, AppError)):
        execute(ctx, prep)
    assert not ctx.transport.calls
    with pytest.raises((ValueError, AppError)):
        ctx.reasoning.adopt_plan(prep["preparedHash"])


def test_source_mutation_after_success_blocks_adoption(planning):
    prep = prepared(planning)
    execute(planning, prep)
    planning.source.write_bytes(b"changed after model result")
    with pytest.raises(ValueError, match="source bytes"):
        planning.reasoning.adopt_plan(prep["preparedHash"])
    assert len(planning.transport.calls) == 1


def test_edit_result_cannot_adopt_as_plan(context):  # noqa: F811
    prep = context.service.prepare("job", "plan", "调整节奏")
    result = asyncio.run(
        context.service.execute(
            prep["preparedHash"], prep["snapshotFingerprint"], Decimal(prep["maxCostCny"])
        )
    )
    assert result["status"] == "completed"
    with pytest.raises(ValueError, match="edit result"):
        context.service.adopt_plan(prep["preparedHash"])
    assert len(context.transport.calls) == 1


def test_plan_proposal_cannot_enter_edit_application(planning):
    prep = prepared(planning)
    execute(planning, prep)
    with pytest.raises(ValueError, match="cannot edit"):
        planning.reasoning.revision_for_application(prep["preparedHash"])


def test_changed_observation_range_rejects_prepared_snapshot(planning):
    from gamingcreator.domain.time import SourceRange

    prep = prepared(planning)
    event = planning.timeline.events[0]
    planning.timeline.events = (
        replace(event, source_range=SourceRange(0, 2_000_000, 30_000_000)),
        *planning.timeline.events[1:],
    )
    with pytest.raises(ValueError, match="inputs changed"):
        execute(planning, prep)
    assert not planning.transport.calls


def test_worker_rechecks_source_after_registration(planning, monkeypatch):
    import gamingcreator.ui.plan_reasoning_jobs as module
    from gamingcreator.ui.plan_reasoning_jobs import save_plan as real_save

    prep = prepared(planning)
    execute(planning, prep)

    def changed_before_save(jobs, directory, request):
        planning.source.write_bytes(b"mutated between submit and execution")
        real_save(jobs, directory, request)

    monkeypatch.setattr(module, "save_plan", changed_before_save)
    adopted = planning.reasoning.adopt_plan(prep["preparedHash"])
    assert finish(planning.jobs, adopted["jobId"])["status"] == "failed"
    assert len(planning.transport.calls) == 1


@pytest.mark.parametrize(
    "value",
    [
        {"action": "prepare_plan", "jobId": "a", "brief": {}},
        {"action": "adopt_plan", "preparedHash": "a", "jobId": "b"},
    ],
)
def test_plan_http_rejects_extra_fields(planning, value):
    with pytest.raises(ValueError, match="fields"):
        reasoning_post(planning.reasoning, value)
    assert not planning.transport.calls


def knowledge_context(ctx):
    from gamingcreator.infrastructure.knowledge_store import KnowledgeStore

    snapshot, _ = original_snapshot(ctx.jobs, ctx.root)
    store = KnowledgeStore(ctx.jobs.repository)
    value = {
        "game": snapshot.brief.game,
        "title": "Registered reference",
        "text": "prefix " + snapshot.brief.objective + " original knowledge",
        "sourceKind": "wiki",
        "sourceLabel": "Registered wiki",
    }
    entry = store.add(value)
    return store, value, entry


def knowledge_output(ctx, prep, entry, uses=None):
    snapshot = ctx.reasoning._current(ctx.reasoning._prepared(prep["preparedHash"]))
    value = output(snapshot, ((3, 1),))
    value["schemaVersion"] = "plan-proposal-v2"
    value["plans"][0]["knowledgeUses"] = (
        uses
        if uses is not None
        else [{"entryId": entry["entryId"], "structureQuote": value["plans"][0]["structure"]}]
    )
    ctx.transport.content = value


def test_knowledge_frozen_quote_replacement_adoption(planning):
    ctx = planning
    store, value, entry = knowledge_context(ctx)
    prep = prepared(ctx)
    assert prep["knowledge"] == [
        {
            **{key: entry[key] for key in ("entryId", "title", "source", "createdAt")},
            "text": entry["text"],
        }
    ]
    replacement = store.add(
        {**value, "replaces": entry["entryId"], "text": value["text"] + " updated"}
    )
    knowledge_output(ctx, prep, entry)
    result = execute(ctx, prep)
    assert result["status"] == "completed"
    messages = ctx.transport.calls[0]["messages"]
    assert messages[0]["content"] == prep["payloadPreview"]["system"] + "\nReturn valid JSON only."
    assert messages[1]["content"] == prep["payloadPreview"]["user"]
    use = result["planPreview"]["plans"][0]["knowledgeUses"][0]
    assert use["entryId"] == entry["entryId"] and use["text"] == entry["text"]
    adopted = ctx.reasoning.adopt_plan(prep["preparedHash"])
    assert finish(ctx.jobs, adopted["jobId"])["status"] == "completed"
    report = ctx.jobs.plan_report(ctx.jobs.directory(adopted["jobId"]))
    assert report["plans"][0]["knowledgeUses"] == [use]
    assert ctx.reasoning.adopt_plan(prep["preparedHash"])["jobId"] == adopted["jobId"]
    assert len(ctx.transport.calls) == 1
    assert prepared(ctx)["knowledge"][0]["entryId"] == replacement["entryId"]


@pytest.mark.parametrize("fault", ["unknown", "quote", "duplicate", "empty", "source"])
def test_knowledge_reference_service_boundaries(planning, fault):
    ctx = planning
    _, _, entry = knowledge_context(ctx)
    prep = prepared(ctx)
    knowledge_output(ctx, prep, entry)
    uses = ctx.transport.content["plans"][0]["knowledgeUses"]
    if fault == "unknown":
        uses[0]["entryId"] = "a" * 64
    elif fault == "quote":
        uses[0]["structureQuote"] = "fabricated quote"
    elif fault == "duplicate":
        uses.append(uses[0].copy())
    elif fault == "empty":
        uses.clear()
    else:
        ctx.source.write_bytes(b"changed footage with knowledge")
        with pytest.raises(ValueError, match="source bytes"):
            execute(ctx, prep)
        assert not ctx.transport.calls
        return
    result = execute(ctx, prep)
    assert result["status"] == ("completed" if fault == "empty" else "failed")
    if fault != "empty":
        with pytest.raises(ValueError):
            ctx.reasoning.adopt_plan(prep["preparedHash"])


def test_zero_match_preserves_v1_request(planning):
    from dataclasses import asdict

    from gamingcreator.application.plan_reasoning import plan_reasoning_request

    ctx = planning
    snapshot, _ = original_snapshot(ctx.jobs, ctx.root)
    store, value, _ = knowledge_context(ctx)
    # Replace the only matching entry with unrelated text and title.
    old = store.entries()[0]
    store.add({**value, "title": "unrelated", "text": "unrelated", "replaces": old["entryId"]})
    prep = prepared(ctx)
    record = ctx.reasoning._prepared(prep["preparedHash"])
    assert not prep["knowledge"]
    assert record["request"] == asdict(plan_reasoning_request(snapshot))


def test_mis_copied_fingerprint_echo_is_recorded_not_trusted(planning):
    """2026-11-09 real send: the model inserted six characters into the 64-hex echo."""
    ctx = planning
    snapshot, _ = original_snapshot(ctx.jobs, ctx.root)
    bad = output(snapshot, ((3, 1),))
    good = bad["snapshotFingerprint"]
    bad["snapshotFingerprint"] = good[:24] + "61b87d" + good[24:58]
    ctx.reasoning.transport = ctx.transport = Transport(bad)
    prep = prepared(ctx)
    result = execute(ctx, prep)
    assert result["status"] == "completed" and result["fingerprintEcho"] == "mismatch"
    assert result["proposal"]["response"]["snapshotFingerprint"] == good
    retained = ctx.reasoning.read_provider_output(prep["preparedHash"])
    assert retained["output"]["snapshotFingerprint"] != good  # original bytes kept
    adopted = ctx.reasoning.adopt_plan(prep["preparedHash"])
    assert finish(ctx.jobs, adopted["jobId"])["status"] == "completed"
    assert len(ctx.transport.calls) == 1


def test_plan_byte_boundary_and_explicit_range_coverage(planning):
    from gamingcreator.application.creation_reasoning import reasoning_text_size
    from gamingcreator.application.plan_proposals import create_plan_snapshot
    from gamingcreator.application.plan_reasoning import (
        fit_plan_context,
        plan_candidate_coverage,
        plan_reasoning_request,
    )

    snapshot, _ = original_snapshot(planning.jobs, planning.root)
    timeline = planning.timeline
    ranges = [
        {"runId": "run", "eventId": "0", "startUs": 0, "endUs": 2_000_000},
        {"runId": "run", "eventId": "1", "startUs": 3_100_000, "endUs": 5_999_999},
    ]

    def explicit(padding):
        timeline.events = (
            timeline.events[0],
            replace(timeline.events[1], observable_facts=("稀有" + "x" * padding,)),
            timeline.events[2],
        )
        return create_plan_snapshot(snapshot.brief, (timeline,), 30, ("0", "1"), ranges)

    padding = 200_000 - reasoning_text_size(plan_reasoning_request(explicit(0)))
    exact = explicit(padding)
    assert reasoning_text_size(plan_reasoning_request(exact)) == 200_000
    assert fit_plan_context(exact) is exact
    over = explicit(padding + 1)
    assert reasoning_text_size(plan_reasoning_request(over)) == 200_001
    fitted = fit_plan_context(over)
    assert reasoning_text_size(plan_reasoning_request(fitted)) <= 200_000
    (coverage,) = plan_candidate_coverage(over, fitted)
    assert coverage["eligibleCount"] == 2
    assert coverage["omittedCount"] == coverage["includedCount"] == 1
    assert not coverage["samplesTruncated"]
    (sample,) = coverage["omittedSamples"]
    assert sample == {
        key: over.payload["candidates"][int(sample["eventId"])][key]
        for key in ("candidateId", "eventId", "startUs", "endUs")
    }
    assert {sample["eventId"], fitted.payload["candidates"][0]["eventId"]} == {"0", "1"}


@pytest.fixture
def long_planning(planning):
    from gamingcreator.domain.time import SourceRange

    ctx = planning
    template = ctx.timeline.events[0]
    duration = 500 * 3_000_000
    asset = ctx.timeline.run.asset
    ctx.timeline.run.asset = replace(
        asset,
        duration_us=duration,
        streams=(replace(asset.streams[0], duration_ts=duration // 1_000_000),),
    )
    rare = {0: "开场信号", 249: "罕见转折", 499: "结尾彩蛋"}
    ctx.timeline.events = tuple(
        replace(
            template,
            event_id=str(index),
            source_range=SourceRange(index * 3_000_000, (index + 1) * 3_000_000, duration),
            observable_facts=(
                "角色沿着峡谷的窄路行进，召唤盾牌后攻击守路的敌人。" * 9 + rare.get(index, ""),
            ),
        )
        for index in range(500)
    )
    return ctx, rare


def test_long_plan_keeps_rare_topics_across_sources(long_planning):
    from gamingcreator.application.plan_proposals import create_plan_snapshot
    from gamingcreator.application.plan_reasoning import fit_plan_context, plan_candidate_coverage

    ctx, rare = long_planning
    snapshot, _ = original_snapshot(ctx.jobs, ctx.root)
    other = timelines()[0]
    other.run.run_id = "second"
    other.events = (replace(other.events[0], run_id="second", event_id="500"),)
    targeted = create_plan_snapshot(
        replace(snapshot.brief, mandatory_topics=tuple(rare.values())), (ctx.timeline, other), 30
    )
    targeted_window = fit_plan_context(targeted)
    assert set(rare) <= {int(row["eventId"]) for row in targeted_window.payload["candidates"]}
    groups = {row["runId"]: row for row in plan_candidate_coverage(targeted, targeted_window)}
    assert groups["run"]["eligibleCount"] == 500 and groups["run"]["omittedCount"] > 0
    assert groups["second"]["eligibleCount"] == groups["second"]["includedCount"] == 1


def test_long_plan_prepares_a_bounded_replayable_window(long_planning, monkeypatch):
    from gamingcreator.application import plan_reasoning
    from gamingcreator.application.creation_reasoning import (
        MAX_REASONING_TEXT_BYTES,
        reasoning_text_size,
    )
    from gamingcreator.application.plan_proposals import validate_plan_proposal
    from gamingcreator.application.plan_reasoning import plan_reasoning_request
    from gamingcreator.ui import creation_reasoning_service

    ctx, _ = long_planning
    asset = ctx.timeline.run.asset
    snapshot, _ = original_snapshot(ctx.jobs, ctx.root)
    assert len(snapshot.clips) == 500
    assert reasoning_text_size(plan_reasoning_request(snapshot)) > MAX_REASONING_TEXT_BYTES

    with monkeypatch.context() as old:
        old.setattr(creation_reasoning_service, "fit_plan_context", lambda snapshot: snapshot)
        old.setattr(creation_reasoning_service, "validate_reasoning_text", lambda request: None)
        old_quote = prepared(ctx)
    with pytest.raises(ValueError, match="Reasoning request exceeds text limit"):
        execute(ctx, old_quote)
    assert not (ctx.reasoning._directory(old_quote["preparedHash"]) / "attempt").exists()

    prep = prepared(ctx)
    model_input = json.loads(prep["payloadPreview"]["user"])["snapshot"]
    selected = model_input["candidates"]
    encoded = sum(len(prep["payloadPreview"][part].encode()) for part in ("system", "user"))
    assert encoded <= MAX_REASONING_TEXT_BYTES
    assert prep["payloadSummary"]["eligibleCandidateCount"] == 500
    assert 0 < prep["payloadSummary"]["clipCount"] == len(selected) < 500
    assert any(int(row["eventId"]) >= 450 for row in selected)
    (coverage,) = prep["candidateCoverage"]
    assert coverage["runId"] == "run" and coverage["sourceSha256"] == asset.sha256
    assert coverage["eligibleCount"] == 500 and coverage["includedCount"] == len(selected)
    included = {row["candidateId"] for row in selected}
    missing = [row for row in snapshot.payload["candidates"] if row["candidateId"] not in included]
    assert coverage["omittedCount"] == len(missing) and coverage["samplesTruncated"]
    assert coverage["omittedSamples"] == [
        {key: row[key] for key in ("candidateId", "eventId", "startUs", "endUs")}
        for row in (missing[0], missing[len(missing) // 2], missing[-1])
    ]

    def no_rerank(_snapshot):
        pytest.fail("A frozen candidate window must be restored without reranking.")

    monkeypatch.setattr(plan_reasoning, "_candidate_order", no_rerank)
    record = ctx.reasoning._prepared(prep["preparedHash"])
    rebuilt = ctx.reasoning._current(record)
    assert rebuilt.fingerprint == prep["snapshotFingerprint"]
    assert rebuilt.payload == model_input
    all_ids = {row["candidateId"] for row in snapshot.payload["candidates"]}
    omitted = (all_ids - {row["candidateId"] for row in selected}).pop()
    first_index = int(selected[0]["candidateId"].split("-")[-1])
    proposal = output(rebuilt, ((first_index,),))
    validate_plan_proposal(rebuilt, proposal)
    proposal["plans"][0]["shots"][0]["candidateId"] = omitted
    with pytest.raises(ValueError, match="Unknown candidate"):
        validate_plan_proposal(rebuilt, proposal)
    assert not ctx.transport.calls

    last_index = int(selected[-1]["candidateId"].split("-")[-1])
    ctx.transport.content = output(rebuilt, ((first_index, last_index),))
    result = execute(ctx, prep)
    assert result["status"] == "completed"
    assert len(ctx.transport.calls) == 1
    adopted = ctx.reasoning.adopt_plan(prep["preparedHash"])
    assert finish(ctx.jobs, adopted["jobId"])["status"] == "completed"
    report = ctx.jobs.plan_report(ctx.jobs.directory(adopted["jobId"]))
    edl = select_edit_decision(report, "dynamic-1")
    assert [row["eventId"] for row in edl["segments"]] == [
        selected[0]["eventId"],
        selected[-1]["eventId"],
    ]
    assert validate_render_plan(edl, report, (ctx.timeline,)).frames == 180
