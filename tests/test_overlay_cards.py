"""Local FFmpeg-generated title cards use the existing immutable sprite and compositor."""

import asyncio
import hashlib
import json
import subprocess
from pathlib import Path

import pytest
from test_overlay_http import http  # noqa: F401

from gamingcreator.domain.creation_overlays import CreationOverlays, OverlayItem
from gamingcreator.infrastructure.overlay_assets import OverlayAssetLibrary
from gamingcreator.infrastructure.overlay_render import overlay_filters
from gamingcreator.ui.overlay_jobs import public_asset, register_asset

TOOL = Path(__file__).resolve().parents[1] / ".tools/ffmpeg/bin/ffmpeg.exe"


@pytest.fixture
def library(tmp_path, monkeypatch):
    if not TOOL.is_file():
        pytest.skip("Project FFmpeg is unavailable")
    monkeypatch.setattr(OverlayAssetLibrary, "_tool", lambda self: str(TOOL))
    return OverlayAssetLibrary(tmp_path)


def _pixels(*args, frames=1):
    return subprocess.run(
        [
            str(TOOL),
            "-v",
            "error",
            "-nostdin",
            *args,
            "-frames:v",
            str(frames),
            "-pix_fmt",
            "rgba",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "-",
        ],
        check=True,
        capture_output=True,
        timeout=30,
    ).stdout


@pytest.mark.parametrize("preset", ["opening", "game"])
def test_card_register_reopen_and_composite_on_light_and_dark(http, preset):  # noqa: F811
    request, assets = http
    status, _, body = request({"kind": "text", "text": "中队 · 玩法速览", "preset": preset})
    assert status == 200, body
    view = json.loads(body)
    card = assets.resolve(view["assetId"], view["assetReceiptSha256"])
    assert view["preset"] == preset and public_asset(card) == view
    assert "preset" not in card.public()  # Existing AI proposal snapshot fields stay exact.
    assert request(path=view["imageUrl"])[2] == card.path.read_bytes()
    w, h = card.width, card.height
    raw = _pixels("-i", str(card.path))
    stride = w * h * 4
    plate = (10 * w + 20) * 4
    stripe = ((h - 8) * w + w // 2 if preset == "opening" else (h // 2) * w + 7) * 4
    assert len(raw) == stride and raw[3] == 0
    assert 230 < raw[plate + 3] < 250 and max(raw[plate : plate + 3]) < 60
    expected = (255, 193, 69) if preset == "opening" else (57, 230, 206)
    assert all(abs(a - b) <= 2 for a, b in zip(raw[stripe : stripe + 3], expected, strict=True))
    assert raw.count(b"\xff" * 4) > 100
    item = OverlayItem(
        "a" * 32, "text", 1, 5, 0, 0, 10000, 2, 1, card.asset_id, card.receipt_sha256, card.text
    )
    inputs, graph = overlay_filters(CreationOverlays((item,)), (card,), 1, 6, 30, w, h, "null", "")
    for color, backing in (("white", 255), ("black", 0)):
        data = _pixels(
            "-f",
            "lavfi",
            "-i",
            f"color={color}:s={w}x{h}:r=30,format=rgba",
            *inputs,
            "-filter_complex_threads",
            "1",
            "-filter_complex",
            graph,
            "-map",
            "[overlay-video]",
            frames=6,
        )
        assert len(data) == 6 * stride
        levels = [data[n * stride + plate] for n in range(6)]
        assert all(levels[n] == backing for n in (0, 1, 5))
        assert levels[3] == levels[4] and levels[3] < 48
        assert abs(2 * levels[2] - levels[3] - backing) <= 3
        full = data[3 * stride : 4 * stride]
        assert full[0] == backing and full.count(b"\xff" * 4) > 100
        assert min(full[stripe : stripe + 3]) >= 45 and max(full[stripe : stripe + 3]) >= 210


def test_v1_text_unchanged_and_v2_preset_bound_to_receipt(library):
    text = "中文" * 16
    plain = asyncio.run(library.register_text(text))
    original = json.loads(plain.path.with_name("receipt.json").read_bytes())
    assert original["schemaVersion"] == 1 and "preset" not in original
    assert original["sourceSha256"] == hashlib.sha256(text.encode()).hexdigest()
    assert "preset" not in public_asset(plain)
    card = asyncio.run(library.register_text(text, preset="game"))
    receipt = card.path.with_name("receipt.json")
    row = json.loads(receipt.read_bytes())
    assert row["schemaVersion"] == 2 and row["preset"] == "game"
    assert row["sourceSha256"] != original["sourceSha256"]
    for change in (
        {"preset": "opening"},
        {"preset": None},
        {"schemaVersion": 1},
        {"preset": "unknown"},
        {"kind": "image"},
        {"schemaVersion": True},
    ):
        raw = json.dumps({**row, **change}, ensure_ascii=False, sort_keys=True).encode()
        receipt.write_bytes(raw)
        with pytest.raises(ValueError):
            library.resolve(card.asset_id, hashlib.sha256(raw).hexdigest())


@pytest.mark.parametrize(
    "change",
    [
        {"preset": None},
        {"preset": True},
        {"preset": []},
        {"preset": "drawbox=x=5"},
        {"text": "{\\pos(1,1)}"},
        {"text": "a\nb"},
        {"text": "x" * 33},
        {"fontPath": "other"},
        {"kind": "image", "fileName": "example.png", "dataBase64": "AAAA"},
    ],
)
def test_card_rejects_arbitrary_style_commands_and_fields(library, change):
    with pytest.raises(ValueError):
        register_asset(library, {"kind": "text", "text": "字卡", "preset": "game", **change})
    assert not library.root.exists()
