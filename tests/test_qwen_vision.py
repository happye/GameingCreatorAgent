"""Offline contracts for the Studio Qwen connection. No network or credentials."""

import json
from dataclasses import replace
from decimal import Decimal
from pathlib import Path

import pytest

from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004, QWEN4_MAX
from gamingcreator.application.providers import ProviderUsage
from gamingcreator.domain.errors import AppError
from gamingcreator.infrastructure.analysis_runtime import require_analysis_config
from gamingcreator.infrastructure.deepseek_vision import _SchemaError
from gamingcreator.infrastructure.local_files import LocalInputReader
from gamingcreator.infrastructure.media_preparation_runtime import require_media_preparation_config
from gamingcreator.infrastructure.qwen_review import parse_review, prepare_review
from gamingcreator.infrastructure.qwen_vision import analysis_payload
from gamingcreator.infrastructure.script_visual import _request

ROOT = Path(__file__).resolve().parents[1]


def test_saved_provider_and_price_stay_paired() -> None:
    old = LocalInputReader().load_config(ROOT / "config.detailed-v6.example.json")
    current = replace(old, provider="bailian", model="qwen4-max", price_version=QWEN4_MAX.version)
    for validate in (require_analysis_config, require_media_preparation_config):
        validate(old)
        validate(current)
        for wrong in (
            replace(current, price_version=DEEPSEEK_FLASH_20261004.version),
            replace(old, price_version=QWEN4_MAX.version),
            replace(current, model=old.model),
            replace(current, provider=old.provider),
            replace(current, vision_prompt_version="phase0-vision-v3", vision_prompt_hash=None),
        ):
            with pytest.raises(AppError):
                validate(wrong)


def test_bailian_usage_is_not_deepseek_pricing() -> None:
    for cached in [0, 41, None]:
        usage = ProviderUsage(499, 47, cached)
        billed = QWEN4_MAX.estimate_usage(usage, "qwen4-max", "qwen4-max", period="offpeak")
        assert billed.cost_cny == Decimal("0.0064")
        assert billed.cached_input_tokens == cached
        assert (
            QWEN4_MAX.estimate_usage(usage, "deepseek-flash", "qwen4-max", period="peak").cost_cny
            is None
        )
    assert (
        QWEN4_MAX.estimate_usage(ProviderUsage(), "qwen4-max", "qwen4-max", period="peak").cost_cny
        is None
    )


def test_strict_review_requires_ordered_motion_evidence() -> None:
    frames = [
        dict(id="f0", evidenceId="f0", position="inside", sha256="a" * 64),
        dict(id="f1", evidenceId="f1", position="inside", sha256="b" * 64),
    ]
    body = dict(verdict="insufficient", frameIds=[], reason="只有灰屏，无法判断。")
    assert parse_review(json.dumps(body), frames) == body
    for ids in [["f1", "f0"], ["f0"], []]:
        with pytest.raises(ValueError):
            parse_review(json.dumps(dict(body, verdict="support", frameIds=ids)), frames)
    with pytest.raises(_SchemaError) as exc:
        parse_review('{"verdict":"support","verdict":"contradict"}', frames)
    assert exc.value.code == "json_duplicate"


def test_qwen_review_and_analysis_use_distinct_strict_schemas() -> None:
    _, payload = _request("qwen4-max", "钓鱼", dict(startUs=0, endUs=1000000), [])
    prepare_review(payload)
    fmt = payload["response_format"]
    assert isinstance(fmt, dict) and fmt["json_schema"]["strict"] is True
    assert set(fmt["json_schema"]["schema"]["required"]) == {"frameIds", "reason", "verdict"}
    _, window = _request("deepseek-flash", "钓鱼", dict(startUs=0, endUs=1000000), [])
    window["thinking"] = {"type": "disabled"}
    analysis_payload(window)
    assert window["model"] == "qwen4-max" and "thinking" not in window
    assert window["enable_thinking"] is False
    schema = window["response_format"]
    assert isinstance(schema, dict) and schema["json_schema"]["schema"]["required"] == ["events"]
