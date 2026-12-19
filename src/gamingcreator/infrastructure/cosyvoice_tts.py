"""Paid cloud speech synthesis through Alibaba Cloud Model Studio (Qwen Audio and CosyVoice), plain HTTP.

The key is read only from the sending process's DASHSCOPE_API_KEY and never written anywhere.
Callers own the fee gate: this module sends exactly one request per call and reports the
billed character count the provider returns (None when it returns none).
"""

from __future__ import annotations

import json
import os
import re
import unicodedata
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import urlparse

if TYPE_CHECKING:
    import httpx

# Only the original receipts omitted the model from voiceId.
LEGACY_MODELS = {"cosyvoice": "cosyvoice-v3-flash", "qwen-tts": "qwen-audio-3.1-tts-plus"}
CLOUD_PREFIXES = tuple(f"{family}:" for family in LEGACY_MODELS)
MAX_TEXT = 2000
MAX_AUDIO_BYTES = 50 * 1024 * 1024
CATALOG = Path(__file__).with_name("tts_models.json")


@dataclass(frozen=True, slots=True)
class Voice:
    model: str
    protocol: str
    rate: float
    name: str
    label: str


@cache
def catalog() -> dict[str, Voice]:
    """One startup snapshot; new models get distinct request, fee and reuse identities."""
    voices: dict[str, Voice] = {}
    for entry in json.loads(CATALOG.read_text(encoding="utf-8")):
        model, family, rate = entry["model"], entry["protocol"], entry["yuanPer10kCharacters"]
        if (
            family not in LEGACY_MODELS
            or not re.fullmatch(r"[\w.-]+", model)
            or (family == "qwen-tts" and "3.1-tts-flash" in model)
            or type(rate) not in (int, float)
            or not 0 < rate < float("inf")
            or round(rate, 1) != rate
        ):
            raise ValueError("请核对 tts_models.json 的模型、协议与每万字符单价（最多一位小数）。")
        for name, label in entry["voices"].items():
            key = name if model == LEGACY_MODELS[family] else f"{model}:{name}"
            if not re.fullmatch(r"[\w.-]+", name) or key in voices:
                raise ValueError("请核对 tts_models.json 中的音色编号。")
            voices[key] = Voice(model, family, rate, name, label)
    return voices


@dataclass(frozen=True, slots=True)
class CloudSpeech:
    audio: bytes
    billed_characters: int | None
    request_id: str


def voice_id(name: str) -> str:
    return f"{catalog()[name].protocol}:{name}"


def voice_name(identifier: str) -> str:
    name = identifier.partition(":")[2]
    if name not in catalog() or identifier != voice_id(name):
        raise ValueError("Requested cloud voice is not offered.")
    return name


def workspace_ready() -> bool:
    return bool(
        re.fullmatch(
            r"[a-zA-Z0-9][a-zA-Z0-9-]{0,62}", os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip()
        )
    )


def endpoint(name: str) -> str:
    workspace = os.environ.get("DASHSCOPE_WORKSPACE_ID", "").strip()
    host = f"{workspace}.cn-beijing.maas.aliyuncs.com" if workspace else "dashscope.aliyuncs.com"
    if (workspace or catalog()[name].protocol == "qwen-tts") and not workspace_ready():
        raise ValueError("请设置北京业务空间 DASHSCOPE_WORKSPACE_ID 后重启工作台。")
    return f"https://{host}/api/v1/services/audio/tts/SpeechSynthesizer"


def estimated_characters(text: str, name: str = "") -> int:
    """Qwen counts Han characters twice, punctuation and other characters once."""
    if name and catalog()[name].protocol == "qwen-tts":
        return len(text) + sum(
            unicodedata.name(c, "").startswith(
                ("CJK UNIFIED IDEOGRAPH-", "CJK COMPATIBILITY IDEOGRAPH-")
            )
            for c in text
        )
    return sum(2 if "⺀" <= char <= "鿿" or "豈" <= char <= "￯" else 1 for char in text)


def validate(text: str, voice: str) -> str:
    if voice not in catalog():
        raise ValueError("Unknown cloud system voice.")
    if not text.strip() or len(text) > MAX_TEXT:
        raise ValueError(f"Text must contain 1..{MAX_TEXT} characters.")
    return endpoint(voice)


def synthesize(
    text: str, voice: str, timeout: float = 60.0, transport: httpx.BaseTransport | None = None
) -> CloudSpeech:
    target = validate(text, voice)
    key = os.environ.get("DASHSCOPE_API_KEY", "")
    if not key.strip() or any(c in key for c in "\r\n"):
        raise ValueError("Set DASHSCOPE_API_KEY in this terminal first.")
    selected = catalog()[voice]
    params = {"text": text, "voice": selected.name, "format": "wav", "sample_rate": 24000}
    if selected.protocol == "qwen-tts":
        params["instruction"] = "请用普通话，像和朋友分享游戏体验一样自然地讲解，关键动作稍加重音。"
    body = {"model": selected.model, "input": params}
    import httpx

    with httpx.Client(
        trust_env=False, follow_redirects=False, timeout=timeout, transport=transport
    ) as client:
        response = client.post(target, json=body, headers={"Authorization": "Bearer " + key})
        if response.status_code != 200:
            # Avoid copying a reflected credential into the permanent billing ledger.
            raise ValueError(f"{selected.model} HTTP {response.status_code}")
        data = response.json()
        url = data["output"]["audio"]["url"]
        parsed = urlparse(url)
        if parsed.scheme not in ("http", "https") or not (parsed.hostname or "").endswith(
            ".aliyuncs.com"
        ):
            raise ValueError("Unexpected audio location in the provider response.")
        audio = client.get(url)
        if audio.status_code != 200 or len(audio.content) > MAX_AUDIO_BYTES:
            raise ValueError(f"Audio download failed (HTTP {audio.status_code}).")
    usage = data.get("usage", {}).get("characters")
    return CloudSpeech(
        audio.content, usage if type(usage) is int else None, str(data.get("request_id", ""))
    )
