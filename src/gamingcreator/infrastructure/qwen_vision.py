"""Beijing Qwen4-Max. Credentials never enter a job, request draft or browser."""

import ctypes
import os
import re
from ctypes import wintypes
from pathlib import Path
from typing import Any

import httpx

from gamingcreator.infrastructure.http_transport import (
    HttpResponse,
    TransportError,
    _read_bounded_body,
)


def _windows_key() -> str:
    path = (
        Path(__file__).resolve().parents[3] / ".cache/workspace/cloud-visual-reviews/beijing.dpapi"
    )
    if os.name != "nt" or not path.is_file():
        return ""

    class Blob(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("data", ctypes.c_void_p)]

    raw = bytes.fromhex(path.read_text(encoding="ascii").strip())
    buf = ctypes.create_string_buffer(raw)
    encrypted = Blob(len(raw), ctypes.addressof(buf))
    plain = Blob()
    if not ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(encrypted), None, None, None, None, 1, ctypes.byref(plain)
    ):
        return ""
    try:
        return ctypes.string_at(plain.data, plain.size).decode("utf-16-le")
    finally:
        ctypes.memset(plain.data, 0, plain.size)
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(plain.data))


def endpoint() -> str:
    workspace = os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip() or "trial"
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,62}", workspace):
        raise TransportError("provider.auth")
    return f"https://{workspace}.cn-beijing.maas.aliyuncs.com/compatible-mode/v1/chat/completions"


def credential() -> str:
    try:
        key = os.getenv("DASHSCOPE_API_KEY", "").strip() or _windows_key()
    except (OSError, ValueError):
        raise TransportError("provider.auth") from None
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise TransportError("provider.auth")
    return key


def structured(name: str, properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "json_schema",
        "json_schema": {"name": name, "strict": True, "schema": object_schema(properties)},
    }


def object_schema(properties: dict[str, Any]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": list(properties),
        "additionalProperties": False,
    }


def review_format() -> dict[str, Any]:
    return structured(
        "visual_review",
        {
            "verdict": {"type": "string", "enum": ["support", "contradict", "insufficient"]},
            "frameIds": {"type": "array", "items": {"type": "string"}},
            "reason": {"type": "string"},
        },
    )


def analysis_payload(payload: dict[str, Any]) -> None:
    text = {"type": "string"}
    strings = {"type": "array", "items": text}
    event = object_schema(
        {
            "startFrameId": text,
            "endFrameId": text,
            "observableFacts": strings,
            "mechanicTags": strings,
            "evidenceIds": strings,
            "uncertainty": {"type": ["string", "null"]},
        }
    )
    payload.pop("thinking")
    payload.update(
        model="qwen4-max",
        enable_thinking=False,
        response_format=structured("game_events", {"events": {"type": "array", "items": event}}),
    )
    for block in payload["messages"][1]["content"]:
        if block["type"] == "image_url":
            block["image_url"].pop("detail", None)
            block["max_pixels"] = 1048576


class QwenVisionTransport:
    async def post(self, payload: dict[str, object], timeout_seconds: float) -> HttpResponse:
        if payload.get("model") != "qwen4-max":
            raise TransportError("provider.transport")
        token = credential()
        try:
            async with httpx.AsyncClient(
                trust_env=False,
                follow_redirects=False,
                timeout=httpx.Timeout(timeout_seconds, connect=min(timeout_seconds, 10)),
            ) as client:
                async with client.stream(
                    "POST",
                    endpoint(),
                    headers={"Authorization": "Bearer " + token, "Accept-Encoding": "identity"},
                    json=payload,
                ) as response:
                    return HttpResponse(response.status_code, await _read_bounded_body(response))
        except httpx.TimeoutException:
            raise TransportError("provider.timeout") from None
        except httpx.HTTPError:
            raise TransportError("provider.network") from None
