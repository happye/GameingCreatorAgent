"""Offline observation contract, with no credential, transport or paid inference."""

import json
from dataclasses import replace
from pathlib import Path

import pytest
from test_deepseek_vision import request_fixture

from gamingcreator.application.analysis_reliability import vision_schema
from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.deepseek_vision import PROMPT_VERSION_V7, _payload
from gamingcreator.infrastructure.observations import (
    TOOL_NAME,
    configure_output,
    parse_observations,
    reparse_reply,
    reply_content,
    retain_reply,
)
from gamingcreator.infrastructure.qwen_vision import analysis_payload


def request(tmp_path):
    original = request_fixture(tmp_path, frames=3)
    return replace(
        original,
        prompt_version=PROMPT_VERSION_V7,
        schema_version=vision_schema(PROMPT_VERSION_V7),
        shot_edges_us=(1_200_000,),
    )


@pytest.mark.parametrize("qwen", [True, False])
def test_strict_schema_for_only_attached_frames(tmp_path: Path, qwen):
    req = request(tmp_path)
    payload = _payload(req, CancellationContext(req.run_id, 2))
    if qwen:
        analysis_payload(payload)
    configure_output(payload, len(req.evidence), qwen=qwen)
    if qwen:
        assert payload["response_format"]["type"] == "json_schema"
        envelope = payload["response_format"]["json_schema"]
        assert "tools" not in payload
        schema = envelope["schema"]
    else:
        assert payload["thinking"] == {"type": "disabled"}
        assert "response_format" not in payload
        envelope = payload["tools"][0]["function"]
        assert payload["tool_choice"]["function"]["name"] == envelope["name"]
        schema = envelope["parameters"]
    assert envelope["strict"] and schema["additionalProperties"] is False
    item = schema["properties"]["observations"]["items"]
    assert item["required"] == ["frames", "content"] and not item["additionalProperties"]
    assert item["properties"]["frames"]["items"]["enum"] == ["f0", "f1", "f2"]
    blocks = payload["messages"][1]["content"]
    assert [b["text"] for b in blocks if b["type"] == "text"] == ["新镜头 f0", "f1", "新镜头 f2"]


def test_partial_keeps_singleton_and_multi_frame_without_extending_time(tmp_path):
    req = request(tmp_path)
    rows = [
        {"frames": ["f1", "f0", "f1"], "content": "数字变化"},
        {"frames": ["f1", "f2"], "content": "跨越镜头"},
        {"frames": ["f8"], "content": "无证据"},
        {"frames": "f2", "content": "出现数字"},
        {"frames": [], "content": "不能补帧"},
    ]
    data = json.dumps({"observations": rows})
    result = parse_observations(data, req)
    assert result.invalid == (1, 2, 4) and result.corrected == 2
    first, last = result.events
    assert first.source_range.start_us == 1_000_000 and first.source_range.end_us == 1_100_001
    assert last.source_range.start_us == 1_200_000 and last.source_range.end_us == 1_200_001
    assert last.evidence_ids == (req.evidence[-1].evidence_id,)
    assert last.uncertainty and not last.mechanic_tags
    receipt = retain_reply(tmp_path, req, data)
    assert receipt == retain_reply(tmp_path, req, data)
    assert receipt["replyStorage"] == "local"
    path = (
        tmp_path / "runs" / req.run_id / "observation-replies" / (receipt["replySha256"] + ".txt")
    )
    details = {
        **receipt,
        "evidenceIds": [e.evidence_id for e in req.evidence],
        "shotEdgesUs": req.shot_edges_us,
    }
    assert reparse_reply(tmp_path, req, details) == result
    path.write_text("{}", encoding="utf8")
    with pytest.raises(ValueError):
        reparse_reply(tmp_path, req, details)
    assert retain_reply(tmp_path, req, "字" * 22000)["replyStorage"] == "over_limit"


def test_duplicate_keys_and_bad_rows_do_not_discard_siblings(tmp_path):
    text = '{"observations":[{"frames":["f0"],"frames":["f1"],"content":"冲突"},null,{"frames":["f2"],"content":"数字"}]}'
    parsed = parse_observations(text, request(tmp_path))
    assert parsed.invalid == (0, 1)
    assert [event.observable_facts for event in parsed.events] == [("数字",)]


def test_strict_transport_modes_are_not_interchangeable():
    raw = '{"observations":[]}'
    args = {"name": TOOL_NAME, "arguments": raw}
    for qwen, reason, values in (
        (True, "stop", {"content": raw}),
        (False, "tool_calls", {"tool_calls": [{"type": "function", "function": args}]}),
    ):
        body = {"choices": [{"finish_reason": reason, "message": {"role": "assistant", **values}}]}
        assert reply_content(body, qwen=qwen) == raw
        with pytest.raises(ValueError):
            reply_content(body, qwen=not qwen)


def test_unquoted_frame_ids_do_not_change_quoted_content_or_validate_foreign_refs(tmp_path):
    raw = '{"observations":[{"frames":[f0,f1],"content":"画面显示 [f7]"},{"frames":[f3],"content":"不存在"}]}'
    result = parse_observations(raw, request(tmp_path))
    assert result.corrected == 1 and result.invalid == (1,)
    assert result.events[0].observable_facts == ("画面显示 [f7]",)
