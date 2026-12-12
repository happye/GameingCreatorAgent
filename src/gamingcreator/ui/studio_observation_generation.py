"""Studio adapters for explicit, individually authorized, single-frame observations."""

import json
import os
from pathlib import Path

from gamingcreator.application.static_observation_generation import (
    StaticGenerationProposal,
    build_static_generation_proposal,
    decimal_text,
    loads_static_generation_authorization,
    proposal_file_bytes,
)
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.http_transport import DEEPSEEK_ENDPOINT, HttpxVisionTransport
from gamingcreator.infrastructure.static_generation_runtime import run_static_generation
from gamingcreator.infrastructure.studio_materials import removed_imports, removed_sources
from gamingcreator.ui.studio_static_observations import load_observation_timeline


def _input(message: str) -> AppError:
    return AppError("input.static_generation", message, ExitCode.INPUT)


def _check_request(value: dict[str, object]) -> None:
    fields = {"project", "run", "action", "collectionId", "evidenceId"}
    action = value.get("action")
    if action not in ("prepare", "dispatch", "resume"):
        raise _input("请选择准备、明确发送或本机接续。")
    if action != "prepare":
        fields.update(("proposalHash", "authorizationJson", "confirmedMaxCny"))
    if action == "dispatch" and value.get("confirmed") is not True:
        raise _input("请确认本次单帧外发与授权金额。")
    expected = fields | ({"confirmed"} if action == "dispatch" else set())
    if set(value) != expected or any(
        not isinstance(value[key], str) or not str(value[key]).strip() for key in fields
    ):
        raise _input("请提供完整的原片、登记帧和对应操作信息。")


def _quote(proposal: StaticGenerationProposal) -> dict[str, object]:
    raw = proposal_file_bytes(proposal).decode("utf-8")
    document = json.loads(raw)
    fields = (
        "runId",
        "mediaId",
        "collectionId",
        "evidenceId",
        "sourceTimeUs",
        "provider",
        "model",
        "imageSha256",
        "reservationCny",
        "priceVersion",
        "parameters",
    )
    return {
        **{key: document[key] for key in fields},
        "proposalHash": proposal.proposal_sha256,
        "proposalJson": raw,
        "endpoint": DEEPSEEK_ENDPOINT,
        "providerRequestsSent": 0,
    }


async def studio_observation_generation(
    project: Path, value: dict[str, object]
) -> dict[str, object]:
    _check_request(value)
    run = str(value["run"])
    timeline = await load_observation_timeline(project, run)
    proposal = build_static_generation_proposal(
        project,
        timeline,
        run_id=run,
        collection_id=str(value["collectionId"]),
        evidence_id=str(value["evidenceId"]),
    )
    action = value["action"]
    if action == "prepare":
        return _quote(proposal)
    if value["proposalHash"] != proposal.proposal_sha256:
        raise _input("报价与当前登记帧不一致，请重新核对。")
    authorization = loads_static_generation_authorization(str(value["authorizationJson"]).encode())
    if value["confirmedMaxCny"] != decimal_text(authorization.max_cost_cny):
        raise _input("确认金额与授权文件不符。")
    if action == "dispatch":
        if proposal.source_sha256 in removed_sources(project) or any(
            removed == run for _, removed in removed_imports(project)
        ):
            raise _input("请先恢复已移除的录像。")
        key = os.environ.get("DEEPSEEK_API_KEY", "")
        if not key.strip() or "\r" in key or "\n" in key:
            raise _input("本机没有有效的 DeepSeek 密钥，本次未发图。")
        result = await run_static_generation(
            project, proposal, authorization, timeline, "dispatch", HttpxVisionTransport
        )
    else:
        result = await run_static_generation(project, proposal, authorization, timeline, "resume")
    result["knownCostCny"] = result["chargeCny"]
    result["unknownCost"] = result["attemptStatus"] != "none" and result["chargeCny"] is None
    return result
