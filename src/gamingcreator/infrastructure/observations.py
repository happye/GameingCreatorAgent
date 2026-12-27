"""Decode only claims tied to supplied frames. Cut times never become action times."""

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

from gamingcreator.application.providers import VisionRequest
from gamingcreator.application.window_segments import remint_events
from gamingcreator.domain.models import SemanticEvent
from gamingcreator.domain.time import SourceInstant
from gamingcreator.infrastructure.local_files import read_bounded, write_exclusive_text
from gamingcreator.infrastructure.local_paths import is_link
from gamingcreator.infrastructure.qwen_vision import object_schema

TOOL_NAME = "save_observations"


def observation_schema(count: int) -> dict[str, Any]:
    frame = {"type": "string", "enum": [f"f{n}" for n in range(count)]}
    row = object_schema(
        {
            "frames": {"type": "array", "items": frame},
            "content": {"type": "string"},
        }
    )
    return object_schema({"observations": {"type": "array", "items": row}})


def configure_output(payload: dict[str, Any], count: int, *, qwen: bool) -> None:
    schema = observation_schema(count)
    if qwen:
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": TOOL_NAME, "strict": True, "schema": schema},
        }
    else:
        payload.pop("response_format")
        payload["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": TOOL_NAME,
                    "strict": True,
                    "parameters": schema,
                },
            }
        ]
        payload["tool_choice"] = {"type": "function", "function": {"name": TOOL_NAME}}


def reply_content(response: dict[str, object], *, qwen: bool) -> str:
    choices = response.get("choices")
    if not isinstance(choices, list) or len(choices) != 1 or not isinstance(choices[0], dict):
        raise ValueError("choices")
    choice = choices[0]
    message = choice.get("message")
    if not isinstance(message, dict) or message.get("role") != "assistant":
        raise ValueError("message")
    if qwen and choice.get("finish_reason") == "stop" and isinstance(message.get("content"), str):
        return cast(str, message["content"])
    calls = message.get("tool_calls")
    if (
        not qwen
        and choice.get("finish_reason") == "tool_calls"
        and isinstance(calls, list)
        and len(calls) == 1
    ):
        call = calls[0]
        if isinstance(call, dict) and call.get("type") == "function":
            fn = call.get("function")
            if (
                isinstance(fn, dict)
                and fn.get("name") == TOOL_NAME
                and isinstance(fn.get("arguments"), str)
            ):
                return cast(str, fn["arguments"])
    raise ValueError("unexpected output mode")


@dataclass(frozen=True)
class ParsedObservations:
    events: tuple[SemanticEvent, ...]
    invalid: tuple[int, ...]
    corrected: int


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any] | None:
    # Ambiguous duplicate keys invalidate only the containing record.
    result = dict(pairs)
    return result if len(result) == len(pairs) else None


def parse_observations(text: str, request: VisionRequest) -> ParsedObservations:
    raw = text.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", raw, re.DOTALL | re.I)
    body = fenced[1] if fenced else raw
    repaired = False
    try:
        data = json.loads(body, object_pairs_hook=_unique)
    except json.JSONDecodeError:
        # Some local decoders emit [f0, f1]. Match only whole arrays outside
        # quoted JSON text. The original frame allowlist still applies below.
        pattern = r'"(?:[^"\\]|\\.)*"|\[\s*f[0-9]+(?:\s*,\s*f[0-9]+)*\s*\]'
        body = re.sub(
            pattern,
            lambda match: (
                match[0] if match[0][0] == '"' else json.dumps(re.findall(r"f[0-9]+", match[0]))
            ),
            body,
        )
        data = json.loads(body, object_pairs_hook=_unique)
        repaired = True
    if not isinstance(data, dict) or not isinstance(data.get("observations"), list):
        raise ValueError("observations")
    corrected = int(repaired or bool(fenced) or len(data) != 1)
    invalid = []
    events = {}
    lookup = {f"f{n}": n for n in range(len(request.evidence))}
    for index, row in enumerate(data["observations"]):
        if not isinstance(row, dict):
            invalid.append(index)
            continue
        frames, content = row.get("frames"), row.get("content")
        if isinstance(frames, str):
            frames = [frames]
            corrected += 1
        if (
            not isinstance(frames, list)
            or not frames
            or not all(isinstance(f, str) and f.strip() in lookup for f in frames)
            or not isinstance(content, str)
            or not 0 < len(content.strip()) <= 1000
            or re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff]", content)
        ):
            invalid.append(index)
            continue
        positions = sorted({lookup[f.strip()] for f in frames})
        corrected += int(frames != [f"f{n}" for n in positions] or len(row) != 2)
        refs = [request.evidence[n] for n in positions]
        first = cast(SourceInstant, refs[0].source_time)
        last = cast(SourceInstant, refs[-1].source_time)
        if any(first.time_us < cut <= last.time_us for cut in request.shot_edges_us):
            invalid.append(index)
            continue
        # SourceRange is half-open. A singleton occupies exactly one clock tick.
        point = len(refs) == 1
        payload = {
            "sourceRange": {
                "startUs": first.time_us,
                "endUs": last.time_us + 1,
                "durationUs": first.duration_us,
            },
            "observableFacts": [content.strip()],
            "mechanicTags": [],
            "evidenceIds": [e.evidence_id for e in refs],
            "modality": "visual",
            "uncertainty": (
                "仅有单帧画面，无法确认动作持续时间。"
                if point
                else "引用画面相同，无法确认连续动作。"
                if len({item.sha256 for item in refs}) == 1
                else None
            ),
        }
        (event,) = remint_events([payload], run_id=request.run_id, media_id=refs[0].media_id)
        corrected += int(event.event_id in events)
        events[event.event_id] = event
    return ParsedObservations(tuple(events.values()), tuple(invalid), corrected)


def retain_reply(project: Path, request: VisionRequest, content: str) -> dict[str, object]:
    """Only the assistant's JSON, never the envelope, reasoning, images or credentials."""
    raw = content.encode("utf8", errors="surrogatepass")
    digest = hashlib.sha256(raw).hexdigest()
    record: dict[str, object] = {"replySha256": digest, "replyBytes": len(raw)}
    if len(raw) > 65536:
        return {**record, "replyStorage": "over_limit"}
    folder = project / "runs" / request.run_id / "observation-replies"
    path = folder / (digest + ".txt")
    try:
        if any(
            is_link(p) for p in (folder.parent.parent, folder.parent, folder, path) if p.exists()
        ):
            raise ValueError
        try:
            write_exclusive_text(path, content)
        except FileExistsError:
            if path.stat().st_size != len(raw) or path.read_bytes() != raw:
                raise ValueError from None
    except (OSError, ValueError):
        return {**record, "replyStorage": "unavailable"}
    return {**record, "replyStorage": "local"}


def reparse_reply(
    project: Path, request: VisionRequest, details: dict[str, Any]
) -> ParsedObservations:
    """Read the recorded response against its original evidence only, without changing the ledger."""
    digest = details.get("replySha256")
    if (
        details.get("replyStorage") != "local"
        or not isinstance(digest, str)
        or not re.fullmatch("[a-f0-9]{64}", digest)
        or not re.fullmatch("[a-zA-Z0-9_-]{1,128}", request.run_id)
        or request.schema_version != "observations-v1"
        or details.get("evidenceIds") != [e.evidence_id for e in request.evidence]
        or tuple(details.get("shotEdgesUs", ())) != request.shot_edges_us
    ):
        raise ValueError("原始回复与这组画面不一致。")
    folder = project / "runs" / request.run_id / "observation-replies"
    path = folder / (digest + ".txt")
    if any(is_link(p) for p in (folder.parent.parent, folder.parent, folder, path)):
        raise ValueError("原始回复路径已变更。")
    raw = read_bounded(path, 65536)
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("原始回复已变更。")
    return parse_observations(raw.decode("utf8"), request)
