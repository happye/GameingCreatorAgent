"""Offline protocol checks, not a sender, account grant or proof of remote publication."""

import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Literal


def single_policy(video_bytes: int, frames: int, fps_numerator: int, fps_denominator: int) -> str:
    """Use the package MP4, never the ZIP. Decimal MB is our conservative local limit."""
    values = (video_bytes, frames, fps_numerator, fps_denominator)
    if any(type(value) is not int or value <= 0 for value in values):
        return "invalid"
    if frames * fps_denominator > 900 * fps_numerator:
        return "reject_duration"
    if video_bytes > 300_000_000:
        return "single_unsupported"
    return "single_recommend_chunked" if video_bytes > 50_000_000 else "single"


def _hex(value: object, size: int = 64) -> bool:
    return isinstance(value, str) and len(value) == size and bool(re.fullmatch("[0-9a-f]+", value))


def _identifier(value: object) -> bool:
    # Encrypted IDs are opaque (including /, + and =); never coerce or truncate them.
    return (
        isinstance(value, str) and 0 < len(value) <= 4096 and all(32 < ord(c) < 127 for c in value)
    )


@dataclass(frozen=True)
class Binding:
    project_id: str
    package_job_id: str
    package_receipt_sha256: str
    archive_sha256: str
    video_sha256: str
    video_bytes: int
    frames: int
    fps_numerator: int
    fps_denominator: int
    review_token: str
    app_binding: str
    account_binding: str
    text_digest: str
    private_status: int

    def __post_init__(self) -> None:
        hashes = (
            self.package_receipt_sha256,
            self.archive_sha256,
            self.video_sha256,
            self.review_token,
            self.app_binding,
            self.account_binding,
            self.text_digest,
        )
        if (
            not isinstance(self.project_id, str)
            or not self.project_id.strip()
            or not _hex(self.package_job_id, 32)
            or not all(_hex(v) for v in hashes)
            or type(self.private_status) is not int
            or self.private_status not in (0, 1, 2)
        ):
            raise ValueError("离线预检缺少项目、包、审核、账号摘要或明确可见范围。")
        policy = self.policy
        if policy == "single_unsupported":
            raise ValueError("平台包视频超过 300 MB，须使用尚未接入的分片上传。")
        if policy == "reject_duration":
            raise ValueError("平台包视频时长超过 15 分钟。")
        if policy == "invalid":
            raise ValueError("平台包视频大小或帧时钟无效。")

    @property
    def policy(self) -> str:
        return single_policy(
            self.video_bytes, self.frames, self.fps_numerator, self.fps_denominator
        )


@dataclass(frozen=True)
class Attempt:
    binding: Binding
    dispatch_attempt: str
    phase: Literal["upload", "create"]
    upload: "Acknowledgement | None" = field(default=None, repr=False)

    @property
    def upload_video_id(self) -> str | None:
        return self.upload.remote_id if self.upload else None

    def __post_init__(self) -> None:
        if not isinstance(self.binding, Binding) or not _hex(self.dispatch_attempt, 32):
            raise ValueError("离线请求关联信息无效。")
        if not (
            (self.phase == "upload" and self.upload is None)
            or (
                self.phase == "create"
                and isinstance(self.upload, Acknowledgement)
                and self.upload.outcome == "uploaded"
                and self.upload.attempt.binding == self.binding
                and self.upload.attempt.dispatch_attempt != self.dispatch_attempt
            )
        ):
            raise ValueError("抖音阶段与上传标识不匹配。")

    def describe(self) -> dict[str, object]:
        """Schema only. Never emit an addressable account, credential, path, body or text."""
        upload = self.phase == "upload"
        return {
            "offlineOnly": True,
            "method": "POST",
            "scope": "video.create.bind",
            "path": "/api/douyin/v1/video/" + ("upload_video/" if upload else "create_video/"),
            "contentType": "multipart/form-data" if upload else "application/json",
            "queryNames": ["open_id"],
            "fieldNames": ["video"] if upload else ["video_id", "text", "private_status"],
            "mediaPolicy": self.binding.policy,
            "requiresSeparateApproval": True,
            "visibilityQuery": "unavailable",
        }


@dataclass(frozen=True)
class Acknowledgement:
    attempt: Attempt
    outcome: Literal["uploaded", "submitted", "outcome_unknown", "rejected"]
    remote_id: str | None = field(default=None, repr=False)
    visibility: Literal["unverified"] = field(default="unverified", init=False)
    visibility_query: Literal["unavailable"] = field(default="unavailable", init=False)
    offline_only: bool = field(default=True, init=False)

    def __post_init__(self) -> None:
        if not isinstance(self.attempt, Attempt):
            raise ValueError("回执缺少本次操作身份。")
        success = "uploaded" if self.attempt.phase == "upload" else "submitted"
        if not (
            (self.outcome == success and _identifier(self.remote_id))
            or (self.outcome in ("outcome_unknown", "rejected") and self.remote_id is None)
        ):
            raise ValueError("回执的结果与操作阶段不符。")


def upload_attempt(binding: Binding, dispatch_attempt: str) -> Attempt:
    return Attempt(binding, dispatch_attempt, "upload")


def create_attempt(binding: Binding, dispatch_attempt: str, uploaded: Acknowledgement) -> Attempt:
    return Attempt(binding, dispatch_attempt, "create", uploaded)


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("Duplicate fields")
    return result


def _finite(value: str) -> float:
    parsed = float(value)
    if not math.isfinite(parsed):
        raise ValueError("Invalid number")
    return parsed


def _parse(attempt: Attempt, http_status: object, body: object) -> Acknowledgement:
    unknown = Acknowledgement(attempt, "outcome_unknown")
    if (
        type(http_status) is not int
        or http_status != 200
        or not isinstance(body, bytes)
        or len(body) > 1_048_576
    ):
        return unknown
    try:
        row = json.loads(
            body.decode("utf-8"),
            object_pairs_hook=_unique,
            parse_float=_finite,
            parse_constant=_finite,
        )
    except (ValueError, RecursionError):
        return unknown
    if not isinstance(row, dict) or set(row) != {"data", "extra"}:
        return unknown
    data, extra = row.get("data"), row.get("extra")
    if not isinstance(data, dict) or not isinstance(extra, dict):
        return unknown
    code, echoed, sub = (
        data.get("error_code"),
        extra.get("error_code"),
        extra.get("sub_error_code", 0),
    )
    if any(type(v) is not int for v in (code, echoed, sub)) or code != echoed or sub != 0:
        return unknown
    if code:
        if code > 0 and not data.keys() & {"video", "video_id", "item_id"}:
            return Acknowledgement(attempt, "rejected")
        return unknown
    if attempt.phase == "upload":
        video = data.get("video")
        if (
            isinstance(video, dict)
            and _identifier(video.get("video_id"))
            and not data.keys() & {"item_id", "video_id"}
        ):
            return Acknowledgement(attempt, "uploaded", video["video_id"])
    elif "video" not in data and _identifier(data.get("item_id")):
        # The optional public video_id and legacy video_status prove no visibility.
        return Acknowledgement(attempt, "submitted", data["item_id"])
    return unknown


def acknowledge(
    expected: Attempt,
    received: Attempt,
    http_status: object,
    body: object,
    prior: Acknowledgement | None = None,
) -> Acknowledgement:
    """Both contexts come from the local caller: the platform does NOT echo these fields.

    A future transport needs durable, independently correlated attempts. This in-memory
    check neither accepts browser-supplied state nor implements retries or dispatch.
    """
    if (
        not isinstance(expected, Attempt)
        or not isinstance(received, Attempt)
        or expected != received
    ):
        raise ValueError("回执与本次操作不匹配。")
    result = _parse(expected, http_status, body)
    if prior is None:
        return result
    if not isinstance(prior, Acknowledgement) or prior.attempt != expected:
        raise ValueError("不可用其他尝试的结果覆盖原回执。")
    if result == prior or result.outcome == "outcome_unknown":
        return prior
    if prior.outcome != "outcome_unknown":
        raise ValueError("同一尝试收到冲突结果，须人工核实。")
    return result
