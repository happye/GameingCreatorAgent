"""Exact local language tokens, without installing a Windows voice or running TTS."""

import json
from unittest.mock import AsyncMock

import pytest
from test_inspection_http import get, workspace

from gamingcreator.application.narration import LocalVoice
from gamingcreator.ui import narration_jobs as jobs


@pytest.mark.parametrize(
    ("language", "expected"),
    [
        ("804", "match"),
        ("0804", "match"),
        ("zh-CN", "match"),
        ("804;409", "match"),
        ("409; 0804 ;411", "match"),
        (" 409 ; ZH-cn ", "match"),
        ("1804;409", "first"),
        ("08040", "first"),
        ("404;zh-Hans;zh-TW", "first"),
        ("", "first"),
    ],
)
def test_prefer_exact_simplified_chinese_token(tmp_path, monkeypatch, language, expected):
    installed = (
        LocalVoice("first", "Local English", "409"),
        LocalVoice("decoy", "Local traditional", "404"),
        LocalVoice("match", "Local multilingual", language),
    )
    monkeypatch.setattr(jobs, "list_local_voices", AsyncMock(return_value=installed))
    result = jobs.voices(tmp_path)
    assert result["defaultVoiceId"] == expected
    assert [v["voiceId"] for v in result["voices"] if not v["paid"]] == ["first", "decoy", "match"]
    assert result["voices"][2]["language"] == language


def test_name_cannot_override_locale_or_enumeration_order(tmp_path, monkeypatch):
    installed = (
        LocalVoice("other", "中文 Chinese", "404"),
        LocalVoice("zh1", "Primary", "804;409"),
        LocalVoice("zh2", "Secondary", "804"),
    )
    monkeypatch.setattr(jobs, "list_local_voices", AsyncMock(return_value=installed))
    assert jobs.voices(tmp_path)["defaultVoiceId"] == "zh1"


def test_voice_endpoint_never_defaults_to_paid_and_keeps_piper(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-only")
    monkeypatch.setenv("DASHSCOPE_WORKSPACE_ID", "ws-example")
    local = AsyncMock(return_value=())
    monkeypatch.setattr(jobs, "list_local_voices", local)
    with workspace(tmp_path) as base:
        status, _, body = get(base, "/api/creation/voices")
        assert status == 200
        data = json.loads(body)
        assert data["defaultVoiceId"] is None
        assert data["voices"] and all(v["paid"] and v["available"] for v in data["voices"])
        monkeypatch.setattr(jobs.piper_local, "configured", lambda root: True)
        status, _, body = get(base, "/api/creation/voices")
        assert status == 200
        assert json.loads(body)["defaultVoiceId"] == jobs.piper_local.VOICE.voice_id
    local.assert_awaited_once()


def test_qwen_can_be_selected_without_sapi_or_piper(tmp_path, monkeypatch):
    from types import SimpleNamespace

    from gamingcreator.infrastructure import sapi_narration

    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-only")
    monkeypatch.delenv("DASHSCOPE_WORKSPACE_ID", raising=False)
    monkeypatch.setattr(sapi_narration, "sys", SimpleNamespace(platform="linux"))
    monkeypatch.setattr(jobs.piper_local, "configured", lambda root: False)
    assert not jobs.voices(tmp_path)["voices"][0]["available"]
    monkeypatch.setenv("DASHSCOPE_WORKSPACE_ID", "ws-example")
    data = jobs.voices(tmp_path)
    assert data["defaultVoiceId"] is None
    voice = data["voices"][0]
    assert voice["voiceId"] == "qwen-tts:xunanchuan_v3.1"
    assert voice["paid"] and voice["available"] and voice["yuanPer10kCharacters"] == 1.4
    assert "test-only" not in str(data)
