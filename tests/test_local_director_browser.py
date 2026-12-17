"""P053: optional two-turn localhost planner, actual Studio, guarded native preview."""

import asyncio
import hashlib
import threading

import httpx
import pytest
from test_e2_saved_director_browser import INSTRUCTION, without_tail_image
from test_inspection_http import workspace
from test_narration_jobs import engine as engine
from test_studio_pair_match_browser import (
    RUN_A,
    RUN_B,
    editor,
    open_parent,
    pending,
    pw,
    save_captions,
    saved_edit,
    seed,
    snapshot,
)

from gamingcreator.ui import local_director

pytestmark = [pytest.mark.browser, pytest.mark.ffmpeg]
PATH = "/api/studio/local-director"
FACTS = (
    (RUN_A, "red", [(2, "起跑失败"), (6, "过桥失败")]),
    (RUN_B, "blue", [(2, "地图"), (10, "采集成功"), (14, "潜水成功")]),
)


def start(page, base, parent, button="本机导演试剪"):
    open_parent(page, base, parent, 3)
    dock = page.locator(".dock.assistant")
    page.get_by_label("一句话修改镜头", exact=True).fill(INSTRUCTION)
    dock.get_by_role("button", name=button).click()
    return dock


@pytest.mark.parametrize("visual", [False, True])
def test_director_end_to_end(tmp_path, engine, monkeypatch, visual):
    calls = []

    def choose(model, port, prompt, facts, options, *, image):
        calls.append((prompt, facts, image))
        return options[0]

    monkeypatch.setenv("GCA_DIRECTOR_PORT", "18769")
    monkeypatch.setenv("GCA_DIRECTOR_MODEL", "test")
    monkeypatch.setattr(local_director, "_ask", choose)
    asyncio.run(seed(tmp_path, observations=FACTS))
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        parent = saved_edit(base, ["起跑失败", "地图", "过桥失败"])
        old, original = editor(base, parent), snapshot(tmp_path)
        proposals = []
        requests = []
        browser = runtime.chromium.launch(headless=True)
        try:
            for _ in range(2):
                page = browser.new_page()
                page.on(
                    "request",
                    lambda req: (
                        requests.append(req.post_data_json) if req.url.endswith(PATH) else None
                    ),
                )
                page.on(
                    "request",
                    lambda req: (
                        proposals.append(req.post_data_json)
                        if req.url.endswith("draft-restore-preview")
                        else None
                    ),
                )
                dock = start(page, base, parent, "本机导演看图试剪" if visual else "本机导演试剪")
                pw.expect(dock).to_contain_text(
                    "已向模型提交候选中镜" if visual else "未看原片", timeout=20000
                )
                pw.expect(dock.locator(".dock-msg")).to_contain_text("两轮均已核对", timeout=20000)
                pw.expect(dock).to_contain_text("13.500–14.500 秒")
                assert len(calls) == 2 and snapshot(tmp_path) == original
                assert len(pending(page)) == 1
            assert len(proposals) == 2 and requests[:2] == requests[2:]
            assert calls[0][2] is None
            if visual:
                assert hashlib.sha256(calls[1][2]).hexdigest() == requests[1]["pick"]["sha256"]
            else:
                assert calls[1][2] is None
            assert calls[0][1]["目标"] == "成功"
            if visual:
                assert calls[1][1] == {"目标画面": "成功"}
            else:
                assert calls[1][1]["首镜"]["画面"] == ["起跑失败"]
                assert calls[1][1]["中镜"]["画面"] == ["潜水成功"]
                assert calls[1][1]["尾镜"]["画面"] == ["过桥失败"]
            assert len(list((tmp_path / ".cache/workspace/creations/director").glob("*.json"))) == 2
            with httpx.Client(base_url=base, trust_env=False, headers={"Origin": base}) as client:
                for patch in (
                    {"first": "f" * 64},
                    {"pick": dict(requests[1]["pick"], extra=True)},
                    {"pick": dict(requests[1]["pick"], startUs=13_500_001, endUs=14_500_001)},
                    {"proof": [dict(row, extra=True) for row in requests[1]["proof"]]},
                    {"work": "c" * 32},
                    {"receipt": "f" * 64},
                    {"pick": dict(requests[1]["pick"], sha256="c" * 64)},
                    {"term": "过桥"},
                ):
                    assert client.post(PATH, json={**requests[1], **patch}).status_code == 400
            assert len(calls) == 2
            open_parent(page, base, parent, 3)
            dock.get_by_role("button", name="重新核对换镜预览").click()
            pw.expect(dock.locator(".dock-msg")).to_contain_text("13.500–14.500 秒")
            apply = dock.get_by_role("button", name="应用", exact=True)
            pw.expect(apply).to_be_disabled()
            dock.get_by_role("checkbox").check()
            apply.click()
            pw.expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_enabled()
            assert snapshot(tmp_path) == original and not pending(page)
            updated = editor(base, save_captions(page))
            assert updated["narration"] == old["narration"] and editor(base, parent) == old
            assert [c["outputFrames"] for c in updated["clips"]] == [90, 30, 90]
            assert updated["clips"][1]["startUs"] == 13_500_000
            assert len(calls) == 2
        finally:
            browser.close()


def test_director_stop_and_cancel(tmp_path, engine, monkeypatch):
    calls = []
    release = threading.Event()
    started = threading.Event()

    def choose(model, port, prompt, facts, options, *, image):
        calls.append(model)
        if model == "wait":
            started.set()
            assert release.wait(15)
            return options[0]
        if model == "lost":
            raise local_director._reject("本机响应丢失")
        if model == "wrong":
            return "B2"
        return "stop" if model == "stop" or "preview" in options else options[0]

    monkeypatch.setattr(local_director, "_ask", choose)
    monkeypatch.setenv("GCA_DIRECTOR_PORT", "18769")
    monkeypatch.delenv("GCA_DIRECTOR_MODEL", raising=False)
    asyncio.run(seed(tmp_path, observations=FACTS))
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        parent = saved_edit(base, ["起跑失败", "地图", "过桥失败"])
        original = snapshot(tmp_path)
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            proposals = []
            page.on(
                "request",
                lambda req: (
                    proposals.append(req.url) if req.url.endswith("draft-restore-preview") else None
                ),
            )
            dock = start(page, base, parent)
            pw.expect(dock).to_contain_text("本机导演未配置")
            for model, msg in (
                ("lost", "本机响应丢失"),
                ("lost", "上次本机导演响应中断"),
                ("stop", "未找到能确认"),
                ("wrong", "最晚匹配事件不一致"),
                ("decline", "复查后未建议"),
            ):
                monkeypatch.setenv("GCA_DIRECTOR_MODEL", model)
                dock.get_by_role("button", name="本机导演试剪").click()
                pw.expect(dock).to_contain_text(msg)
                assert not pending(page) and snapshot(tmp_path) == original
            monkeypatch.setenv("GCA_DIRECTOR_MODEL", "wait")
            dock.get_by_role("button", name="本机导演试剪").click()
            assert started.wait(8)
            dock.get_by_role("button", name="停止本机导演").click()
            pw.expect(dock).to_contain_text("已停止等待")
            release.set()
            assert not proposals and not pending(page) and snapshot(tmp_path) == original
            dock.get_by_role("button", name="预览改动").click()
            pw.expect(dock).to_contain_text("13.500–14.500 秒")
            assert len(proposals) == 1 and calls == [
                "lost",
                "stop",
                "wrong",
                "decline",
                "decline",
                "wait",
            ]
        finally:
            release.set()
            browser.close()


@pytest.mark.parametrize("missing", [True, False])
def test_director_stops_before_model_without_evidence_or_over_limit(
    tmp_path, engine, monkeypatch, missing
):
    monkeypatch.setenv("GCA_DIRECTOR_PORT", "18769")
    monkeypatch.setenv("GCA_DIRECTOR_MODEL", "test")
    monkeypatch.setattr(local_director, "_ask", lambda *a, **kw: pytest.fail("unexpected call"))
    observations = FACTS
    if not missing:
        rows = [(2, "地图")] + [(10, f"采集物品{i}") for i in range(59)] + [(14, "潜水成功")]
        observations = (FACTS[0], (RUN_B, "blue", rows))
    asyncio.run(seed(tmp_path, observations=observations))
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        parent = saved_edit(base, ["起跑失败", "地图", "过桥失败"])
        if missing:
            parent = without_tail_image(base, parent)
        original = snapshot(tmp_path)
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            dock = start(page, base, parent, button="本机导演看图试剪")
            pw.expect(dock.locator(".dock-msg")).to_contain_text(
                "缺少可复核的画面采样帧" if missing else "1–60 条画面记录"
            )
            assert not pending(page) and snapshot(tmp_path) == original
            assert not (tmp_path / ".cache/workspace/creations/director").exists()
        finally:
            browser.close()
