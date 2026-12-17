"""Stage B AI brief understanding (2026-11-12): bounded fields, no invented game, budget path."""

import asyncio
from hashlib import sha256

import pytest
from test_creation_jobs import service  # noqa: F401
from test_creation_reasoning_http import http  # noqa: F401
from test_creation_reasoning_service import Transport
from test_creation_revision_jobs import revisions  # noqa: F401

from gamingcreator.application.brief_reasoning import (
    PROMPT_VERSION,
    PROMPT_VERSION_V2,
    PROMPT_VERSION_V3,
    SCHEMA_VERSION,
    SCHEMA_VERSION_V2,
    SCHEMA_VERSION_V3,
    brief_request,
    brief_snapshot,
    validate_brief,
)
from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004
from gamingcreator.ui.creation_jobs import CreationJobs
from gamingcreator.ui.creation_reasoning_service import CreationReasoningService

# The J1 fifth-trial sentence the rule parser got wrong ("技能解说" became the type).
SENTENCE = (
    "给新玩家做1分钟漫画群星3V3和1V1玩法展示，讲可玩角色介绍、技能解说、玩法思路和特色，发B站"
)
GAMES = ["漫画群星：大集结", "其他游戏"]


def answer(snapshot, **change):
    return {
        "schemaVersion": SCHEMA_VERSION_V3,
        "snapshotFingerprint": snapshot.fingerprint,
        "game": "漫画群星：大集结",
        "contentType": "feature_showcase",
        "targetDurationSeconds": 60,
        "platforms": ["bilibili"],
        "excludedPlatforms": [],
        "platformConflict": False,
        "audience": "新玩家",
        "tone": None,
        "mandatoryTopics": ["3V3", "1V1", "可玩角色介绍", "技能解说", "玩法思路", "特色"],
        "exclude": [],
        "notes": "",
        **change,
    }


def v2_answer(snapshot, **change):
    result = answer(snapshot)
    del result["excludedPlatforms"], result["platformConflict"]
    return {**result, "schemaVersion": SCHEMA_VERSION_V2, **change}


def legacy_answer(snapshot, **change):
    result = v2_answer(snapshot)
    del result["platforms"]
    return {**result, "schemaVersion": SCHEMA_VERSION, "platform": "bilibili", **change}


def test_snapshot_is_text_only_and_stable():
    snapshot = brief_snapshot(SENTENCE, [*GAMES, GAMES[0], "", 3])
    assert snapshot.payload == {"sentence": SENTENCE, "knownGames": GAMES}
    request = brief_request(snapshot)
    assert snapshot.fingerprint in request.user and SENTENCE in request.user
    assert brief_snapshot(SENTENCE, GAMES).fingerprint == snapshot.fingerprint
    for bad in ("", "  ", "长" * 501, None):
        with pytest.raises(ValueError):
            brief_snapshot(bad, GAMES)


def test_ai_fields_match_the_rule_result_shape_and_keep_every_topic():
    snapshot = brief_snapshot(SENTENCE, GAMES)
    brief = validate_brief(snapshot, legacy_answer(snapshot))
    fields = brief["fields"]
    assert brief["parser"] == "ai-deepseek-v1" and brief["fingerprintEcho"] == "exact"
    assert fields["objective"] == SENTENCE  # the user's words are never replaced
    assert fields["contentType"] == "feature_showcase" and fields["targetDuration"] == 60
    assert fields["mandatoryTopics"] == [
        "3V3",
        "1V1",
        "可玩角色介绍",
        "技能解说",
        "玩法思路",
        "特色",
    ]
    assert fields["game"] == "漫画群星：大集结" and "tone" not in fields and "exclude" not in fields
    assert "类型：玩法展示" in brief["recognized"] and "平台：B站" in brief["recognized"]


def test_output_is_bounded_and_never_invents_a_game():
    snapshot = brief_snapshot(SENTENCE, GAMES)
    loose = validate_brief(
        snapshot,
        legacy_answer(
            snapshot,
            snapshotFingerprint="x",
            game="漫画群星：大集结".upper(),
            mandatoryTopics=[
                "#技能解说",
                "技能解说",
                "长" * 50,
                " ",
                *[f"t{i}" for i in range(12)],
            ],
            audience="新\x07玩家",
            notes="n" * 300,
        ),
    )
    assert loose["fingerprintEcho"] == "mismatch" and len(loose["notes"]) == 200
    assert loose["fields"]["mandatoryTopics"][:2] == ["技能解说", "长" * 30]
    assert (
        len(loose["fields"]["mandatoryTopics"]) == 10 and loose["fields"]["audience"] == "新 玩家"
    )
    # A game in the sentence but not known is kept as written; one from nowhere is refused.
    assert (
        validate_brief(snapshot, legacy_answer(snapshot, game="漫画群星"))["fields"]["game"]
        == "漫画群星"
    )
    for bad in (
        legacy_answer(snapshot, game="原神"),
        legacy_answer(snapshot, contentType="vlog"),
        legacy_answer(snapshot, platform="youtube"),
        legacy_answer(snapshot, targetDurationSeconds=60.5),
        legacy_answer(snapshot, targetDurationSeconds=True),
        legacy_answer(snapshot, targetDurationSeconds=0),
        legacy_answer(snapshot, mandatoryTopics="角色、技能"),
        legacy_answer(snapshot, audience=3),
        legacy_answer(snapshot, notes=None),
        legacy_answer(snapshot, schemaVersion="v0"),
        {**legacy_answer(snapshot), "objective": "改写"},
        [],
    ):
        with pytest.raises(ValueError):
            validate_brief(snapshot, bad)


def test_v2_platforms_are_exact_ordered_supported_list():
    snapshot = brief_snapshot(SENTENCE, GAMES, prompt_version=PROMPT_VERSION_V2)
    brief = validate_brief(snapshot, v2_answer(snapshot, platforms=["douyin", "bilibili"]))
    assert brief["fields"]["platforms"] == ["douyin", "bilibili"]
    assert brief["fields"]["platform"] == "douyin"
    assert "平台：抖音、B站" in brief["recognized"]
    unspecified = validate_brief(snapshot, v2_answer(snapshot, platforms=[]))["fields"]
    assert unspecified["platforms"] == [] and "platform" not in unspecified
    for invalid in (None, "bilibili", ["bilibili", "bilibili"], ["youtube"], [{}]):
        with pytest.raises(ValueError, match="ordered list"):
            validate_brief(snapshot, v2_answer(snapshot, platforms=invalid))
    with pytest.raises(ValueError, match="Unsupported brief schema"):
        validate_brief(snapshot, v2_answer(snapshot, schemaVersion=SCHEMA_VERSION))


def test_v2_platform_exclusions_are_not_content_bans():
    sentence = "原来打算发抖音，改发B站和快手，不发抖音，别讲抖音教程。"
    snapshot = brief_snapshot(sentence, GAMES, prompt_version=PROMPT_VERSION_V2)
    output = v2_answer(snapshot, platforms=["bilibili", "kuaishou"], exclude=["抖音", "抖音教程"])
    brief = validate_brief(snapshot, output)
    assert brief["fields"]["exclude"] == ["抖音教程"]
    assert brief["fields"]["platforms"] == ["bilibili", "kuaishou"]
    assert "不发布到：抖音" in brief["recognized"]
    assert "platformConflict" not in brief["fields"]
    assert output["exclude"] == ["抖音", "抖音教程"]
    conflict = validate_brief(snapshot, v2_answer(snapshot, platforms=["douyin"]))
    assert conflict["fields"]["platformConflict"]
    negative = brief_snapshot("不发B站", GAMES, prompt_version=PROMPT_VERSION_V2)
    fields = validate_brief(negative, v2_answer(negative, platforms=[], exclude=["B 站"]))["fields"]
    assert fields["excludedPlatforms"] == ["bilibili"] and "exclude" not in fields


def test_service_brief_runs_within_budget_once(tmp_path):
    jobs = CreationJobs(tmp_path)
    sentence = SENTENCE + "、抖音"
    snapshot = brief_snapshot(sentence, GAMES)
    transport = Transport(answer(snapshot, platforms=["bilibili", "douyin"]))
    reasoning = CreationReasoningService(
        jobs, price_snapshot=DEEPSEEK_FLASH_20261004, transport=transport
    )
    prepared = reasoning.prepare_brief(sentence, GAMES)
    assert prepared["purpose"] == "brief" and prepared["budget"]["eligible"]
    assert (prepared["promptVersion"], prepared["schemaVersion"]) == (
        PROMPT_VERSION_V3,
        SCHEMA_VERSION_V3,
    )
    assert prepared["maxOutputTokens"] == 2048
    assert "platforms: all explicitly requested platforms" in prepared["payloadPreview"]["system"]
    assert prepared["payloadSummary"] == {"textOnly": True, "inputFrames": 0, "clipCount": 0}
    assert prepared["snapshotFingerprint"] == snapshot.fingerprint
    send = reasoning.execute_within_budget
    result = asyncio.run(send(prepared["preparedHash"], prepared["snapshotFingerprint"]))
    assert result["status"] == "completed", result
    assert result["brief"]["fields"]["mandatoryTopics"][2] == "可玩角色介绍"
    assert result["brief"]["fields"]["platforms"] == ["bilibili", "douyin"]
    assert result["billing"]["knownCostCny"] is None
    # Replay returns the stored result; nothing is sent twice.
    assert asyncio.run(send(prepared["preparedHash"], prepared["snapshotFingerprint"])) == result
    assert len(transport.calls) == 1 and reasoning.read_result(prepared["preparedHash"]) == result
    with pytest.raises(ValueError):
        reasoning.revision_for_application(prepared["preparedHash"])
    # Unknown cost remains reserved, in both caps.
    again = reasoning.prepare_brief(sentence, GAMES)["budget"]
    assert again["videoSpentCny"] == prepared["budget"]["ceilingCny"]
    assert again["monthSpentCny"] == prepared["budget"]["ceilingCny"]


@pytest.mark.parametrize(
    ("version", "schema", "system_sha", "reply"),
    [
        (
            PROMPT_VERSION,
            SCHEMA_VERSION,
            "d5b806458b9a974f9a1211e519c39ded563082c807eb7eaddea55ba56138d1ca",
            legacy_answer,
        ),
        (
            PROMPT_VERSION_V2,
            SCHEMA_VERSION_V2,
            "28b81cebb774bcbf5a935276ae0a96f24aa29726d2c7b03b3ca0acf96daca37c",
            v2_answer,
        ),
    ],
)
def test_pending_legacy_brief_executes_and_recovers_with_frozen_prompt(
    tmp_path, version, schema, system_sha, reply
):
    jobs = CreationJobs(tmp_path)
    original = CreationReasoningService(jobs, price_snapshot=DEEPSEEK_FLASH_20261004)
    snapshot = brief_snapshot(SENTENCE, GAMES, prompt_version=version)
    assert sha256(brief_request(snapshot).system.encode()).hexdigest() == system_sha
    prepared = original._prepare(snapshot, "", "", "", "", "brief")
    assert (prepared["promptVersion"], prepared["schemaVersion"]) == (
        version,
        schema,
    )
    path = original._directory(prepared["preparedHash"]) / "prepared.json"
    frozen = path.read_bytes()
    transport = Transport(reply(snapshot))
    reopened = CreationReasoningService(
        jobs, price_snapshot=DEEPSEEK_FLASH_20261004, transport=transport
    )
    result = asyncio.run(
        reopened.execute_within_budget(prepared["preparedHash"], snapshot.fingerprint)
    )
    assert result["status"] == "completed", result
    assert result["brief"]["fields"]["platform"] == "bilibili"
    if version == PROMPT_VERSION:
        assert "platforms" not in result["brief"]["fields"]
    else:
        assert result["brief"]["fields"]["platforms"] == ["bilibili"]
    assert "excludedPlatforms" not in result["brief"]["fields"]
    assert reopened.read_result(prepared["preparedHash"]) == result
    assert len(transport.calls) == 1 and path.read_bytes() == frozen


@pytest.mark.parametrize("legacy_response", [False, True])
def test_service_brief_bad_output_is_kept_and_not_retried(tmp_path, legacy_response):
    jobs = CreationJobs(tmp_path)
    snapshot = brief_snapshot(SENTENCE, GAMES)
    transport = Transport(
        legacy_answer(snapshot) if legacy_response else answer(snapshot, game="原神")
    )
    reasoning = CreationReasoningService(
        jobs, price_snapshot=DEEPSEEK_FLASH_20261004, transport=transport
    )
    prepared = reasoning.prepare_brief(SENTENCE, GAMES)
    send = reasoning.execute_within_budget
    result = asyncio.run(send(prepared["preparedHash"], prepared["snapshotFingerprint"]))
    assert result["status"] == "failed" and result["failureStage"] == "validate_proposal"
    assert "brief" not in result and result["providerOutputSha256"]
    assert reasoning.read_result(prepared["preparedHash"]) == result
    with pytest.raises(ValueError):
        asyncio.run(send(prepared["preparedHash"], prepared["snapshotFingerprint"]))
    assert len(transport.calls) == 1


def test_reasoning_http_prepare_brief_exact_fields(http):  # noqa: F811
    request, transport, _, _ = http
    value = {"action": "prepare_brief", "text": SENTENCE, "games": GAMES}
    status, prepared = request(value)
    assert status == 200 and prepared["purpose"] == "brief", prepared
    for bad in (
        {**value, "extra": "x"},
        {"action": "prepare_brief", "text": SENTENCE},
        {**value, "games": "漫画群星"},
        {**value, "games": [1]},
        {**value, "games": ["g"] * 51},
        {**value, "text": ""},
        {**value, "text": 3},
    ):
        assert request(bad)[0] == 400, bad
    assert not transport.calls


def test_v3_platform_conflict_does_not_project_a_guess():
    snapshot = brief_snapshot("发B站或者抖音，暂时没定", GAMES, prompt_version=PROMPT_VERSION_V3)
    responses = (
        answer(snapshot, platforms=["bilibili", "douyin"], platformConflict=True),
        answer(snapshot, platforms=["bilibili"], excludedPlatforms=["bilibili"]),
    )
    for model_output in responses:
        fields = validate_brief(snapshot, model_output)["fields"]
        assert fields["platformConflict"] is True and fields["platforms"] == []
        assert "platform" not in fields
    for invalid in (
        answer(snapshot, excludedPlatforms=["youtube"]),
        answer(snapshot, excludedPlatforms=["douyin", "douyin"]),
        answer(snapshot, platformConflict="false"),
    ):
        with pytest.raises(ValueError):
            validate_brief(snapshot, invalid)
