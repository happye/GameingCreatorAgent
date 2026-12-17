"""One consented Qwen review. Never resend when a receipt is missing or invalid."""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from gamingcreator.application.pricing import QWEN4_MAX
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.deepseek_vision import _json, _SchemaError, _usage
from gamingcreator.infrastructure.http_transport import TransportError
from gamingcreator.infrastructure.local_files import read_bounded, write_exclusive_text
from gamingcreator.infrastructure.qwen_vision import QwenVisionTransport, credential, review_format
from gamingcreator.infrastructure.script_visual import _answer_hash, _verdict


def prepare_review(payload: dict[str, Any]) -> None:
    payload.update(enable_thinking=False, response_format=review_format())
    for part in payload["messages"][1]["content"]:
        if part["type"] == "image_url":
            part["max_pixels"] = 1048576


def parse_review(content: str, frames: list[dict[str, Any]]) -> dict[str, Any]:
    answer = _json(content)
    if set(answer) != {"verdict", "frameIds", "reason"}:
        raise ValueError("review fields")
    _verdict(answer, frames)
    return answer


async def check_qwen(
    directory: Path, payload: dict[str, Any], identity: dict[str, Any]
) -> dict[str, Any]:
    prepare_review(payload)
    identity.update(
        provider="bailian",
        priceVersion=QWEN4_MAX.version,
        requestSha256=hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest(),
    )
    encoded = json.dumps(identity, ensure_ascii=False, sort_keys=True)
    call = hashlib.sha256(encoded.encode()).hexdigest()
    intent = directory / f"visual-{call}.json"
    result = directory / f"visual-{call}-result.json"
    if intent.exists():
        if not result.is_file() or result.is_symlink() or read_bounded(intent) != encoded.encode():
            raise AppError(
                "input.review_pending", "上次核对尚无可核验的回执，未重复发送。", ExitCode.INPUT
            )
        saved = json.loads(read_bounded(result))
        if (
            saved.get("callId") != call
            or saved.get("answerSha256") != _answer_hash(call, saved.get("answer"))
            or "error" in saved
        ):
            raise AppError(
                "storage.review", "上次核对未成功或记录有变，未重复发送。", ExitCode.STORAGE
            )
        return {
            **identity,
            "callId": call,
            **_verdict(saved["answer"], identity["frames"]),
            "costCny": saved["costCny"],
        }
    try:
        credential()
    except TransportError:
        raise AppError(
            "provider.auth", "请先配置百炼北京区 API Key。", ExitCode.ENVIRONMENT
        ) from None
    try:
        write_exclusive_text(intent, encoded)
    except FileExistsError:
        raise AppError(
            "input.review_pending", "该候选正在核对，未重复发送。", ExitCode.INPUT
        ) from None
    receipt: dict[str, Any] = dict(
        schemaVersion=identity["schemaVersion"],
        callId=call,
        requestedAt=datetime.now(UTC).isoformat(),
        costCny=None,
    )
    stage = "请求"
    try:
        response = await QwenVisionTransport().post(payload, 90)
        receipt.update(
            status=response.status_code, responseSha256=hashlib.sha256(response.body).hexdigest()
        )
        if response.status_code != 200:
            raise TransportError("provider.transport")
        stage = "响应结构"
        obj: Any = _json(response.body)
        receipt.update(model=obj.get("model"), requestId=obj.get("id"), usage=obj.get("usage"))
        stage = "模型和用量"
        fee = QWEN4_MAX.estimate_usage(
            _usage(obj), obj.get("model"), identity["model"], period="peak"
        )
        if fee.cost_cny is None:
            raise ValueError("unverified usage")
        receipt["costCny"] = str(fee.cost_cny)
        stage = "生成结束状态"
        choice = obj["choices"][0]
        receipt.update(finishReason=choice["finish_reason"])
        if choice["finish_reason"] != "stop":
            raise ValueError("incomplete")
        stage = "回答格式或帧引用"
        answer = parse_review(choice["message"]["content"], identity["frames"])
        receipt.update(answer=answer, answerSha256=_answer_hash(call, answer))
    except (TransportError, _SchemaError, KeyError, IndexError, TypeError, ValueError) as exc:
        receipt.update(stage=stage, error=getattr(exc, "code", type(exc).__name__))
        raise AppError(
            "provider.cloud_review",
            f"百炼核对未完成（{stage}，{receipt['error']}）。已保留回执，未自动重试。",
            ExitCode.PROVIDER,
        ) from None
    finally:
        write_exclusive_text(result, json.dumps(receipt, ensure_ascii=False))
    return {
        **identity,
        "callId": call,
        **_verdict(answer, identity["frames"]),
        "costCny": receipt["costCny"],
    }
