"""Pilot C wiring on a registered test pattern. Embeddings, voice and visual answers are fixtures."""

import asyncio
import base64
import hashlib
import json
from fractions import Fraction

import httpx
import pytest
from test_benchmark_source_clock_browser import ROOT
from test_retrieval import SynonymFixture
from test_sqlite_store import CONFIG, HASH
from test_studio_crosscut_browser import PROJECT, RUN_A, _ffmpeg, playwright
from test_studio_script_first_browser import ACTION, ACTION_SCRIPT, NARRATIONS
from test_studio_script_first_browser import script_first as script_first

from gamingcreator.application.media import SamplingParameters
from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.models import SemanticEvent
from gamingcreator.domain.time import SourceRange
from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor
from gamingcreator.infrastructure.local_embeddings import LocalEmbeddingProvider
from gamingcreator.infrastructure.script_visual import _verdict
from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore

pytestmark = pytest.mark.browser


@pytest.fixture
def crosscut_media(tmp_path, monkeypatch, request):
    """Use the script fixture's fake narration, but serve actual runs, retrieval and frame bytes."""
    description, rate = request.param
    source = tmp_path / "synthetic.mp4"
    _ffmpeg(
        "-f", "lavfi", "-i", "testsrc2=size=160x90:rate=24:duration=6", "-c:v", "libx264", source
    )
    project = tmp_path / PROJECT

    async def seed():
        store = await SqliteTimelineStore.open(project)
        try:
            bundle = await FfmpegMediaProcessor(ROOT).preprocess(
                source,
                project / "runs" / RUN_A / "media",
                SamplingParameters(interval_seconds=Fraction(1, rate)),
                CancellationContext(RUN_A, 60),
            )
            await store.create_run(RUN_A, bundle.asset, CONFIG)
            await store.begin_stage(RUN_A, "media", HASH)
            await store.persist_media_bundle(RUN_A, bundle)
            await store.begin_stage(RUN_A, "vision", HASH)
            event = SemanticEvent(
                f"{RUN_A}:{bundle.asset.media_id}:event:000000",
                bundle.asset.media_id,
                RUN_A,
                SourceRange(1_000_000, 4_000_000, bundle.asset.duration_us),
                (description,),
                (),
                tuple(
                    bundle.images[i].evidence_id for i in ([1, 2, 3] if rate == 1 else [5, 8, 10])
                ),
                "visual",
                None,
            )
            await store.persist_timeline(RUN_A, "vision", (event,), (), HASH)
            await store.complete_run(RUN_A)
            return bundle.images
        finally:
            await store.close()

    monkeypatch.setattr(LocalEmbeddingProvider, "from_manifest", lambda *_: SynonymFixture())
    return tmp_path, asyncio.run(seed()), {}, None


@pytest.mark.parametrize("script_first", ["visual"], indirect=True)
@pytest.mark.parametrize(
    ("crosscut_media", "initial"),
    [
        pytest.param(("驾驶舱附近出现角色。", 1), "待补画面", id="gap"),
        pytest.param(("角色离开驾驶舱。", 1), "1.750–3.250 秒 · 匹配「离开驾驶舱」", id="matched"),
    ],
    indirect=["crosscut_media"],
)
def test_one_sentence_reviews_original_order_and_waits_for_confirmation(
    script_first, monkeypatch, initial
):
    page, images, posts, _ = script_first
    monkeypatch.setenv("GCA_VISION_MODEL", "fixture")
    monkeypatch.setenv("GCA_VISION_PORT", "12123")
    calls = []

    def respond(client, request, **kwargs):
        assert str(request.url) == "http://127.0.0.1:12123/v1/chat/completions"
        blocks = json.loads(request.content)["messages"][1]["content"]
        calls.append(json.loads(blocks[0]["text"])["query"])
        assert [json.loads(block["text"])["sourceUs"] for block in blocks[1::2]] == [
            0,
            1_000_000,
            2_000_000,
            3_000_000,
            4_000_000,
        ]
        assert [
            base64.b64decode(block["image_url"]["url"].split(",")[1]) for block in blocks[2::2]
        ] == [image.path.read_bytes() for image in images[:5]]
        answer = {"verdict": "support", "frameIds": ["f1", "f2"], "reason": "模拟动作依据"}
        return httpx.Response(
            200, request=request, json={"choices": [{"message": {"content": json.dumps(answer)}}]}
        )

    monkeypatch.setattr(httpx.Client, "send", respond)
    expect = playwright.expect
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面", exact=True)
    dialog.get_by_label("定稿正文").fill(ACTION_SCRIPT)
    dialog.get_by_role("button", name="锁定稿件并找画面").click()
    row = dialog.locator("[data-script-shot='2']")
    expect(row).to_contain_text(initial)
    expect(row.get_by_text("按这句找片", exact=True)).to_be_visible()
    row.get_by_text("按这句找片", exact=True).click()
    expect(row.get_by_text("本机看图核对", exact=True)).to_be_visible()
    assert not calls and [url for url, _ in posts] == [NARRATIONS]
    with page.expect_response("**/api/script-visual-review") as response:
        row.get_by_text("本机看图核对", exact=True).click()
    expect(row).to_contain_text("画面支持")
    expect(row).to_contain_text(initial)
    expect(row.get_by_label("更多已登记帧")).to_have_count(0)
    expect(row).to_contain_text("输入 5 帧，引用 2 帧")
    requests = []
    page.on("request", lambda request: requests.append(request.url))
    with page.expect_download() as download:
        row.get_by_role("button", name="下载核对记录（JSON）").click()
    audit = json.loads(download.value.path().read_bytes())
    original = response.value.json()
    assert audit == {
        "schemaVersion": "script-visual-audit-v1",
        "sampling": "standard",
        "model": "fixture",
        "verdict": "support",
        "startUs": 1_000_000,
        "endUs": 4_000_000,
        "queryJsonSha256": hashlib.sha256(
            json.dumps(ACTION, ensure_ascii=False).encode()
        ).hexdigest(),
        **{k: original[k] for k in ("sourceSha256", "promptSha256", "searchSha256", "callId")},
        "frames": [
            dict(
                sourceUs=i * 1_000_000,
                position="before" if i == 0 else "after" if i == 4 else "inside",
                sha256=hashlib.sha256(image.path.read_bytes()).hexdigest(),
                cited=i in (1, 2),
            )
            for i, image in enumerate(images[:5])
        ],
    }
    assert not requests
    expect(row).to_contain_text(initial)
    row.get_by_text("确认选用这段", exact=True).click()
    expect(row).to_contain_text("0.750–2.250 秒 · 手动选段")
    expect(dialog.locator("[data-script-shot='1']")).to_contain_text("待补画面")
    expect(row.get_by_text("按这句找片", exact=True)).to_have_count(0)
    assert calls == [ACTION]
    assert [url for url, _ in posts] == [NARRATIONS]


@pytest.mark.parametrize("script_first", ["visual"], indirect=True)
@pytest.mark.parametrize("crosscut_media", [("角色离开驾驶舱。", 4)], indirect=True)
def test_more_registered_frames_are_explicit_and_keep_the_original_witness(
    script_first, monkeypatch
):
    page, images, _, _ = script_first
    monkeypatch.setenv("GCA_VISION_MODEL", "fixture")
    monkeypatch.setenv("GCA_VISION_PORT", "12123")
    calls = []

    def respond(client, request, **kwargs):
        assert str(request.url) == "http://127.0.0.1:12123/v1/chat/completions"
        blocks = json.loads(request.content)["messages"][1]["content"]
        calls.append([base64.b64decode(b["image_url"]["url"].split(",")[1]) for b in blocks[2::2]])
        answer = {"verdict": "insufficient", "frameIds": [], "reason": "模拟缺证"}
        return httpx.Response(
            200, request=request, json={"choices": [{"message": {"content": json.dumps(answer)}}]}
        )

    monkeypatch.setattr(httpx.Client, "send", respond)
    page.get_by_role("button", name="按稿找画面", exact=True).click()
    dialog = page.get_by_role("dialog", name="按稿找画面", exact=True)
    dialog.get_by_label("定稿正文").fill(ACTION_SCRIPT)
    dialog.get_by_role("button", name="锁定稿件并找画面").click()
    row = dialog.locator("[data-script-shot='2']")
    row.get_by_text("按这句找片", exact=True).click()
    option = row.get_by_label("更多已登记帧")
    playwright.expect(option).not_to_be_checked()

    def check():
        row.get_by_text("本机看图核对", exact=True).click()
        with page.expect_download() as download:
            row.get_by_text("下载核对记录（JSON）").click()
        return json.loads(download.value.path().read_bytes())

    standard = check()
    option.check()
    assert len(calls) == 1
    dense = check()
    assert dense["sampling"] == "registered-dense-v1" and dense["callId"] != standard["callId"]
    for key in (
        "model",
        "sourceSha256",
        "startUs",
        "endUs",
        "queryJsonSha256",
        "promptSha256",
        "searchSha256",
    ):
        assert dense[key] == standard[key]
    # Same two neighbours; image 5 is the first event witness, off the default grid.
    for output, sent, indices in (
        (standard, calls[0], [3, 4, 5, 6, 8, 11, 13, 15, 16]),
        (dense, calls[1], range(3, 17)),
    ):
        assert sent == [images[i].path.read_bytes() for i in indices]
        assert [f["sourceUs"] for f in output["frames"]] == [i * 250_000 for i in indices]
    option.uncheck()
    playwright.expect(row).to_contain_text("输入 9 帧，引用 0 帧")
    playwright.expect(row).to_contain_text("1.750–3.250 秒 · 匹配")
    assert len(calls) == 2


def test_support_needs_two_different_ordered_observations_inside_the_event():
    frames = [
        {"evidenceId": f"f{i}", "id": f"img-{i}", "position": position, "sha256": digest}
        for i, (position, digest) in enumerate(
            [("before", "a"), ("inside", "b"), ("inside", "b"), ("inside", "c")]
        )
    ]
    for ids in (["f0", "f1"], ["f1"], ["f1", "f2"], ["f3", "f1"], ["f1", "f9"]):
        with pytest.raises(ValueError):
            _verdict({"verdict": "support", "frameIds": ids, "reason": "测试"}, frames)
    for verdict, ids in [("contradict", ["f1"]), ("insufficient", [])]:
        assert (
            _verdict({"verdict": verdict, "frameIds": ids, "reason": "测试"}, frames)["verdict"]
            == verdict
        )
