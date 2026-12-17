"""CosyVoice HTTP adapter against a mock transport; no network, no key on disk."""

import json

import httpx
import pytest

from gamingcreator.infrastructure import cosyvoice_tts as tts


def transport(
    seen, status=200, url="https://dashscope-result-bj.oss-cn-beijing.aliyuncs.com/a.wav"
):
    def handle(request):
        seen.append(request)
        if request.method == "GET":
            return httpx.Response(200, content=b"RIFFwav")
        body = {"request_id": "r1", "output": {"audio": {"url": url}}, "usage": {"characters": 12}}
        return httpx.Response(status, json=body)

    return httpx.MockTransport(handle)


def test_synthesize_posts_voice_and_downloads_audio(monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "k")
    monkeypatch.delenv("DASHSCOPE_WORKSPACE_ID", raising=False)
    seen = []
    speech = tts.synthesize("你好", "longxiu_v3", transport=transport(seen))
    assert speech.audio == b"RIFFwav" and speech.billed_characters == 12
    post = seen[0]
    assert post.url == "https://dashscope.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer"
    assert post.headers["Authorization"] == "Bearer k"
    assert json.loads(post.content)["input"] == {
        "text": "你好",
        "voice": "longxiu_v3",
        "format": "wav",
        "sample_rate": 24000,
    }


@pytest.mark.parametrize(
    "env, voice, url, status",
    [
        ({}, "longxiu_v3", None, 200),  # no key
        ({"DASHSCOPE_API_KEY": "k"}, "nobody", None, 200),  # unknown voice
        ({"DASHSCOPE_API_KEY": "k"}, "longxiu_v3", "https://evil.example/a.wav", 200),
        ({"DASHSCOPE_API_KEY": "k"}, "longxiu_v3", None, 401),
    ],
)
def test_refusals(monkeypatch, env, voice, url, status):
    monkeypatch.delenv("DASHSCOPE_API_KEY", raising=False)
    for name, value in env.items():
        monkeypatch.setenv(name, value)
    kwargs = {} if url is None else {"url": url}
    with pytest.raises(ValueError):
        tts.synthesize("你好", voice, transport=transport([], status, **kwargs))


def test_fee_estimate_counts_chinese_twice():
    assert tts.estimated_characters("你好ab") == 6


def test_qwen_sends_only_to_workspace_and_counts_han_not_punctuation(monkeypatch):
    monkeypatch.setenv("DASHSCOPE_API_KEY", "test-only.1")
    monkeypatch.delenv("DASHSCOPE_WORKSPACE_ID", raising=False)
    seen = []
    with pytest.raises(ValueError, match="DASHSCOPE_WORKSPACE_ID"):
        tts.synthesize("中 文。", "xunanchuan_v3.1", transport=transport(seen))
    assert not seen
    monkeypatch.setenv("DASHSCOPE_WORKSPACE_ID", "ws-example")
    speech = tts.synthesize("中 文。", "xunanchuan_v3.1", transport=transport(seen))
    post, download = seen
    assert post.url == (
        "https://ws-example.cn-beijing.maas.aliyuncs.com/api/v1/services/audio/tts/SpeechSynthesizer"
    )
    assert post.headers["Authorization"] == "Bearer test-only.1"
    assert "Authorization" not in download.headers
    body = json.loads(post.content)
    assert body["model"] == "qwen-audio-3.1-tts-plus"
    assert body["input"]["voice"] == "xunanchuan_v3.1"
    assert body["input"]["text"] == "中 文。" and "游戏" in body["input"]["instruction"]
    assert body["input"]["format"] == "wav" and body["input"]["sample_rate"] == 24000
    assert speech.billed_characters == 12
    assert tts.estimated_characters("中 文。", "xunanchuan_v3.1") == 6
    assert tts.estimated_characters("中A文123", "xunanchuan_v3.1") == 8
