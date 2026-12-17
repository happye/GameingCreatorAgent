"""One explicitly confirmed cloud check of a saved Studio search, outside the editor."""

import argparse
import asyncio
import hashlib
import json
import os
import re
import sys
from datetime import UTC, datetime
from decimal import Decimal
from getpass import getpass
from pathlib import Path
from typing import Any

import httpx

from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004, pricing_period
from gamingcreator.application.search_detail_query import (
    search_snapshot_sha256,
    verified_search_timelines,
)
from gamingcreator.domain.errors import AppError
from gamingcreator.infrastructure.deepseek_vision import _json, _SchemaError, _usage
from gamingcreator.infrastructure.http_transport import (
    DEEPSEEK_ENDPOINT,
    HttpxVisionTransport,
    TransportError,
    _read_bounded_body,
)
from gamingcreator.infrastructure.local_files import write_exclusive_text
from gamingcreator.infrastructure.project_search_files import read_project_search
from gamingcreator.infrastructure.qwen_review import parse_review, prepare_review
from gamingcreator.infrastructure.script_visual import PROMPT, _request, _verdict, _window
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore
from gamingcreator.infrastructure.studio_materials import removed_sources

DS = "deepseek-flash"
QWEN = "qwen4-max"
OUT = Path(".cache/workspace/cloud-visual-reviews")


def beijing() -> str:
    workspace = os.getenv("DASHSCOPE_WORKSPACE_ID", "").strip() or "trial"
    if not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,62}", workspace):
        raise SystemExit("百炼业务空间 ID 格式错误。")
    return f"https://{workspace}.cn-beijing.maas.aliyuncs.com"


def headers(model: str) -> dict[str, str]:
    name = "DEEPSEEK_API_KEY" if model == DS else "DASHSCOPE_API_KEY"
    key = os.getenv(name, "").strip()
    if not key and model == QWEN and sys.stdin.isatty():
        key = getpass("粘贴百炼北京区 API Key，按回车（隐藏输入） ").strip()
    if not key or not key.isascii() or not key.isprintable() or " " in key:
        raise SystemExit(f"请配置 {name}。")
    return {"Authorization": "Bearer " + key, "Accept-Encoding": "identity"}


async def check(model: str) -> None:
    url = "https://api.deepseek.com/models" if model == DS else beijing() + "/api/v1/models"
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=15) as client:
        response = await client.get(
            url, headers=headers(model), params={} if model == DS else {"model": model}
        )
    if response.status_code != 200:
        raise SystemExit(f"查询模型失败 HTTP {response.status_code}，请检查 API Key、地域和权限。")
    body = response.json()
    ids = (
        [m["id"] for m in body["data"]]
        if model == DS
        else [m["model"] for m in body["output"]["models"]]
    )
    if model not in ids:
        raise SystemExit(f"账号的模型列表里没有 {model}。")
    print(f"{model} 已通过模型列表查询。未发送图片或发起推理。")


async def prepare(args: argparse.Namespace) -> tuple[dict[str, Any], dict[str, Any]]:
    project = args.project.resolve(strict=True)
    search = args.search
    if not search:
        results = list((project / "project-searches").glob("*/result.json"))
        if not results:
            raise SystemExit("请先在工作台按这句找片。")
        search = max(results, key=lambda path: path.stat().st_mtime_ns).parent.name
    doc = read_project_search(project, search)
    digest = search_snapshot_sha256(doc)
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        timelines = await verified_search_timelines(store, doc, digest)
    finally:
        await store.close()
    ranked: Any = doc["candidates"]
    visual = [c for c in ranked if c["eventId"] is not None][:3]
    if args.rank > len(visual):
        raise SystemExit("没有这条画面候选。")
    candidate = visual[args.rank - 1]
    if candidate["sourceSha256"] in removed_sources(project):
        raise SystemExit("该素材已移除。")
    timeline = timelines[candidate["runId"]]
    window = _window(timeline, candidate, dense=args.dense)
    query = str(doc["query"])
    frames, payload = _request(args.model, query, candidate, window)
    if args.model == DS:
        payload["thinking"] = {"type": "disabled"}
    else:
        prepare_review(payload)
    identity = {
        k: candidate[k]
        for k in ("candidateId", "runId", "eventId", "sourceSha256", "startUs", "endUs")
    }
    identity.update(
        schemaVersion=1,
        searchId=search,
        searchSha256=digest,
        frames=frames,
        query=query,
        model=args.model,
        promptSha256=hashlib.sha256(PROMPT.encode()).hexdigest(),
        requestSha256=hashlib.sha256(
            json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
        ).hexdigest(),
    )
    return identity, payload


def estimate(model: str, data: dict[str, object], sent: datetime) -> Decimal | None:
    usage = _usage(data)
    actual = data.get("model")
    if not isinstance(actual, str):
        return None
    if model == DS:
        tariff = DEEPSEEK_FLASH_20261004
        return tariff.estimate_usage(usage, actual, DS, period=pricing_period(sent)[0]).cost_cny
    if actual != QWEN or usage.input_tokens is None or usage.output_tokens is None:
        return None
    # Beijing standard list price, before free quota and discounts.
    return Decimal(10 * usage.input_tokens + 30 * usage.output_tokens) / 1_000_000


async def review(identity: dict[str, Any], payload: dict[str, Any], *, send: bool) -> None:
    model = identity["model"]
    endpoint = (
        DEEPSEEK_ENDPOINT if model == DS else beijing() + "/compatible-mode/v1/chat/completions"
    )
    print("云端服务", model, endpoint)
    print("口播", json.dumps(identity["query"], ensure_ascii=False))
    print(
        "原片 SHA-256",
        identity["sourceSha256"],
        "候选区间（微秒）",
        identity["startUs"],
        identity["endUs"],
    )
    print(
        "共",
        len(identity["frames"]),
        "张图，原片秒数",
        [f["sourceUs"] / 1e6 for f in identity["frames"]],
    )
    print(
        "每百万 Token 输入/输出标价（元）",
        "高峰 2/8，空闲 1/4" if model == DS else "北京 10/30",
        "最多输出 384 Token。",
    )
    folder = OUT / model / identity["requestSha256"]
    if (folder / "intent.json").exists():
        raise SystemExit(f"已有发送记录，请核对 {folder}，不会再次扣费。")
    if not send:
        print("本次仅预览。确认需要发送时加 -Send。")
        return
    if (
        not sys.stdin.isatty()
        or input("向上述服务发送所列图片、时间、口播和核对提示词，按量计费。确认请输入 SEND ")
        != "SEND"
    ):
        raise SystemExit("已取消。")
    auth = headers(model)
    now = datetime.now(UTC)
    identity.update(endpoint=endpoint, requestedAt=now.isoformat(), tariffDate="2026-12-17")
    write_exclusive_text(folder / "intent.json", json.dumps(identity, ensure_ascii=False, indent=2))
    evidence: dict[str, Any] = dict(
        schemaVersion=1, requestSha256=identity["requestSha256"], estimatedCny=None
    )
    try:
        if model == DS:
            r = await HttpxVisionTransport().post(payload, 90)
            status, raw = r.status_code, r.body
        else:
            async with httpx.AsyncClient(
                trust_env=False, follow_redirects=False, timeout=90
            ) as client:
                async with client.stream("POST", endpoint, headers=auth, json=payload) as response:
                    status, raw = response.status_code, await _read_bounded_body(response)
        evidence.update(httpStatus=status, responseSha256=hashlib.sha256(raw).hexdigest())
        if status != 200:
            raise SystemExit(f"请求失败 HTTP {status}，请在服务商控制台核对用量。")
        data: Any = _json(raw)
        cost = estimate(model, data, now)
        evidence.update(
            actualModel=data.get("model"),
            usage=data.get("usage"),
            estimatedCny=str(cost) if cost is not None else None,
        )
        if cost is None:
            raise SystemExit("模型或计费数据未核实，请核对服务商记录。")
        choice = data["choices"][0]
        evidence["finishReason"] = choice["finish_reason"]
        if choice["finish_reason"] != "stop":
            raise SystemExit("模型未完整返回判断。")
        content = choice["message"]["content"]
        answer = parse_review(content, identity["frames"]) if model == QWEN else _json(content)
        evidence.update(_verdict(answer, identity["frames"]))
        print(
            evidence["verdict"],
            json.dumps(evidence["reason"], ensure_ascii=False),
            "标价估算（元）",
            cost,
        )
    except _SchemaError as exc:
        evidence["error"] = exc.code
        raise
    finally:
        write_exclusive_text(
            folder / "receipt.json", json.dumps(evidence, ensure_ascii=False, indent=2)
        )
        print("核对记录", folder)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", choices=[QWEN, DS], default=QWEN)
    parser.add_argument("--project", type=Path)
    parser.add_argument("--search")
    parser.add_argument("--rank", type=int, choices=[1, 2, 3], default=1)
    parser.add_argument("--dense", action="store_true")
    parser.add_argument("--send", action="store_true")
    args = parser.parse_args()
    if args.project is None:
        if args.search or args.dense or args.send:
            parser.error("请指定工作台项目目录。")
        await check(args.model)
    else:
        identity, payload = await prepare(args)
        await review(identity, payload, send=args.send)


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except AppError as exc:
        raise SystemExit(exc.message) from None
    except (
        OSError,
        httpx.HTTPError,
        TransportError,
        _SchemaError,
        ValueError,
        KeyError,
        TypeError,
        IndexError,
        EOFError,
    ) as exc:
        raise SystemExit(
            f"核对中止（{type(exc).__name__}）。若已有发送记录，请先核对回执。"
        ) from None
