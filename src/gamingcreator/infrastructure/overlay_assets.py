"""Immutable local PNG/GIF assets and fixed-font text sprites; no client paths."""

import hashlib
import json
import os
import re
import shutil
import struct
import tempfile
import zlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from uuid import uuid4

from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.creation_overlays import (
    CreationOverlays,
    OverlayAssetMetadata,
    validate_asset_budget,
    validate_overlay_text,
)
from gamingcreator.infrastructure.ffmpeg_filters import filter_path
from gamingcreator.infrastructure.local_files import read_bounded
from gamingcreator.infrastructure.local_paths import is_link
from gamingcreator.infrastructure.media_process import MediaOutputLimit, run_media_process

MAX_PNG_BYTES = 8 * 1024**2


def _safe(path: Path) -> Path:
    path = Path(os.path.abspath(path))
    if str(path).startswith("\\\\") or any(is_link(p) for p in (path, *path.parents)):
        raise ValueError("Overlay storage must be local and contain no links.")
    return path


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _gif(data: bytes) -> tuple[int, int]:
    if (
        not 13 < len(data) <= MAX_PNG_BYTES
        or data[:6] not in (b"GIF87a", b"GIF89a")
        or data[-1:] != b";"
    ):
        raise ValueError("需要完整的 GIF，文件最大 8 MiB。")
    width, height = struct.unpack_from("<HH", data, 6)
    if not (0 < width <= 4096 and 0 < height <= 4096 and width * height <= 16_000_000):
        raise ValueError("GIF 尺寸超过图层像素上限。")
    return width, height


def _png(data: bytes) -> tuple[int, int]:
    if not 0 < len(data) <= MAX_PNG_BYTES or data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("A bounded PNG is required.")
    offset, dimensions, ended = 8, None, False
    while offset < len(data):
        if offset + 12 > len(data):
            raise ValueError("Incomplete PNG chunk.")
        size = struct.unpack_from(">I", data, offset)[0]
        kind = data[offset + 4 : offset + 8]
        end = offset + 12 + size
        if (
            end > len(data)
            or zlib.crc32(data[offset + 4 : end - 4]) != struct.unpack_from(">I", data, end - 4)[0]
        ):
            raise ValueError("Invalid PNG chunk.")
        if offset == 8:
            if kind != b"IHDR" or size != 13:
                raise ValueError("PNG must start with IHDR.")
            width, height = struct.unpack_from(">II", data, offset + 8)
            if not (0 < width <= 4096 and 0 < height <= 4096 and width * height <= 16_000_000):
                raise ValueError("PNG dimensions exceed the pixel budget.")
            dimensions = width, height
        elif kind == b"IHDR":
            raise ValueError("Duplicate PNG header.")
        if kind in {b"acTL", b"fcTL", b"fdAT"}:
            raise ValueError("Animated PNG is unsupported.")
        if kind == b"IEND":
            if size or end != len(data):
                raise ValueError("PNG has trailing data.")
            ended = True
        offset = end
    if dimensions is None or not ended:
        raise ValueError("Incomplete PNG.")
    return dimensions


def _text_source(text: str, preset: str | None) -> bytes:
    text = validate_overlay_text(text)
    if preset is None:
        return text.encode()
    if (
        not isinstance(preset, str)
        or preset not in ("opening", "game", "game-slide", "chapter")
        or len(text) > 32
    ):
        raise ValueError("字卡仅支持开场标题或游戏名条，最多 32 个单行文字。")
    return b"overlay-card-v2:" + preset.encode() + b"\0" + text.encode()


def _ass(text: str, preset: str | None = None) -> str:
    # Presets use a larger glyph raster, not ASS control codes supplied by the client.
    size, bold = (84, -1) if preset else (28, 0)
    return (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 4096\nPlayResY: 128\nWrapStyle: 2\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, "
        "Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Default,Microsoft YaHei,{size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,"
        f"{bold},0,0,0,100,100,0,0,1,0,0,7,16,16,16,1\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
        f"Dialogue: 0,0:00:00.00,0:00:01.00,Default,,0,0,0,,{text}\n"
    )


def _sprite_filter(pixels: bytes, preset: str | None) -> str:
    points = [i // 4 for i in range(3, len(pixels), 4) if pixels[i]]
    if not points:
        raise ValueError("Text has no visible glyphs.")
    xs, ys = [i % 4096 for i in points], [i // 4096 for i in points]
    if max(xs) >= 4094 or max(ys) >= 126 or min(xs) <= 1 or min(ys) <= 1:
        raise ValueError("Text exceeds the fixed sprite canvas.")
    if preset is None:
        return f"crop={max(xs) + 3}:{max(ys) + 3}:0:0"
    # Draw a dark translucent plate *behind* the actual glyph bounds. Keep
    # the outer four pixels transparent for scaling and independent handoff.
    w, h = max(xs) - min(xs) + 1, max(ys) - min(ys) + 1
    if preset == "opening":
        x, y = 48, 28
        width, height = w + 96, h + 64
        stripe = f"x={width // 3}:y={height - 8}:w={width // 3}:h=8:color=0xFFC145"
    else:
        x, y = 36, 20
        width, height = w + 60, h + 40
        stripe = f"x=0:y=0:w=10:h={height}:color=0x39E6CE"
    if width + 8 > 4096:
        raise ValueError("字卡太宽，请缩短文字。")
    return (
        f"crop={w}:{h}:{min(xs)}:{min(ys)}[glyph];"
        f"color=c=0x111C30@0.94:s={width}x{height},format=rgba,"
        f"drawbox={stripe}:t=fill[plate];"
        f"[plate][glyph]overlay=x={x}:y={y}:format=rgb:shortest=1,"
        f"pad={width + 8}:{height + 8}:4:4:color=black@0,format=rgba"
    )


@dataclass(frozen=True, slots=True)
class OverlayAsset:
    asset_id: str
    receipt_sha256: str
    kind: str
    width: int
    height: int
    path: Path
    text: str | None = None
    sprite_sha256: str = ""
    preset: str | None = None

    def public(self) -> dict[str, Any]:
        result: dict[str, Any] = {
            "assetId": self.asset_id,
            "assetReceiptSha256": self.receipt_sha256,
            "kind": self.kind,
            "width": self.width,
            "height": self.height,
        }
        if self.kind == "text":
            result["text"] = self.text
        return result


class OverlayAssetLibrary:
    def __init__(self, repository: Path):
        self.repository = _safe(repository)
        self.root = self.repository / "artifacts/overlay-assets"

    def _tool(self) -> str:
        return str(self.repository / ".tools/ffmpeg/bin/ffmpeg.exe")

    async def _decode(self, path: Path, context: CancellationContext) -> None:
        await run_media_process(
            [
                self._tool(),
                "-v",
                "error",
                "-xerror",
                "-nostdin",
                "-protocol_whitelist",
                "file",
                *(
                    ["-f", "gif", "-ignore_loop", "1"]
                    if path.suffix == ".gif"
                    else ["-f", "image2", "-c:v", "png"]
                ),
                "-i",
                str(path),
                "-f",
                "null",
                "-",
            ],
            context,
        )

    async def register_gif(self, data: bytes) -> OverlayAsset:
        width, height = _gif(data)
        directory = self._directory()
        path = directory / "sprite.gif"
        with path.open("xb") as stream:
            stream.write(data)
        await self._decode(path, CancellationContext("overlay-gif", 30))
        return self._publish(directory, data, width, height, None, gif=True)

    async def register_png(
        self,
        raw_bytes: bytes,
        original_name: str | None = None,
        context: CancellationContext | None = None,
    ) -> OverlayAsset:
        context = context or CancellationContext("overlay-png", 30)
        context.check_cancelled()
        width, height = _png(raw_bytes)
        # The optional display name is never a path or part of persisted identity.
        if original_name is not None and (
            not isinstance(original_name, str) or len(original_name) > 255
        ):
            raise ValueError("Overlay filename is too long.")
        directory = self._directory()
        path = directory / "sprite.png"
        with path.open("xb") as stream:
            stream.write(raw_bytes)
        await self._decode(path, context)
        context.check_cancelled()
        return self._publish(directory, raw_bytes, width, height, None)

    def _directory(self) -> Path:
        _safe(self.root).mkdir(parents=True, exist_ok=True)
        if shutil.disk_usage(self.root).free < 256 * 1024**2:
            raise ValueError("Insufficient free space for overlay assets.")
        directory = _safe(self.root / uuid4().hex)
        directory.mkdir()
        return directory

    async def register_text(
        self,
        text: str,
        context: CancellationContext | None = None,
        *,
        preset: str | None = None,
    ) -> OverlayAsset:
        _text_source(text, preset)
        context = context or CancellationContext("overlay-text", 30)
        context.check_cancelled()
        scratch = _safe(self.repository / ".cache/scratch")
        scratch.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="overlay-", dir=scratch) as temporary:
            work = Path(temporary)
            ass = work / "text.ass"
            ass.write_text(_ass(text, preset), encoding="utf-8")
            target = work / "sprite.png"
            escaped = filter_path(ass)
            await run_media_process(
                [
                    self._tool(),
                    "-v",
                    "error",
                    "-nostdin",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=c=black@0:s=4096x128,format=rgba",
                    "-vf",
                    f"ass=filename={escaped}:alpha=1",
                    "-frames:v",
                    "1",
                    "-fs",
                    str(MAX_PNG_BYTES),
                    str(target),
                ],
                context,
                output_limit=MediaOutputLimit(target, MAX_PNG_BYTES, 256 * 1024**2, 16 * 1024**2),
            )
            # Measure actual glyph bounds: refuse clipping, then crop the shared sprite.
            result = await run_media_process(
                [
                    self._tool(),
                    "-v",
                    "error",
                    "-i",
                    str(target),
                    "-f",
                    "rawvideo",
                    "-pix_fmt",
                    "rgba",
                    "-",
                ],
                context,
                max_stdout_bytes=4096 * 128 * 4,
            )
            filters = _sprite_filter(result.stdout, preset)
            cropped = work / "cropped.png"
            await run_media_process(
                [
                    self._tool(),
                    "-v",
                    "error",
                    "-i",
                    str(target),
                    "-vf",
                    filters,
                    "-frames:v",
                    "1",
                    "-fs",
                    str(MAX_PNG_BYTES),
                    str(cropped),
                ],
                context,
                output_limit=MediaOutputLimit(cropped, MAX_PNG_BYTES, 256 * 1024**2, 16 * 1024**2),
            )
            raw = read_bounded(cropped, MAX_PNG_BYTES)
            width, height = _png(raw)
        context.check_cancelled()
        directory = self._directory()
        with (directory / "sprite.png").open("xb") as stream:
            stream.write(raw)
        return self._publish(directory, raw, width, height, text, preset)

    def _publish(
        self,
        directory: Path,
        raw: bytes,
        width: int,
        height: int,
        text: str | None,
        preset: str | None = None,
        *,
        gif: bool = False,
    ) -> OverlayAsset:
        receipt = {
            "schemaVersion": 3 if gif else (1 if preset is None else 2),
            **({"preset": preset} if preset is not None else {}),
            "assetId": directory.name,
            "kind": "image" if text is None else "text",
            "width": width,
            "height": height,
            "spriteSha256": _sha(raw),
            "sourceSha256": _sha(raw if text is None else _text_source(text, preset)),
            "text": text,
        }
        data = json.dumps(receipt, ensure_ascii=False, sort_keys=True).encode()
        with (directory / "receipt.json").open("xb") as stream:
            stream.write(data)
        return self.resolve(directory.name, _sha(data))

    def resolve(self, asset_id: str, receipt_sha256: str) -> OverlayAsset:
        if not isinstance(asset_id, str) or not re.fullmatch("[a-f0-9]{32}", asset_id):
            raise ValueError("Invalid overlay asset identity.")
        if not isinstance(receipt_sha256, str) or not re.fullmatch("[a-f0-9]{64}", receipt_sha256):
            raise ValueError("Invalid overlay receipt identity.")
        directory = _safe(self.root / asset_id)
        data = read_bounded(_safe(directory / "receipt.json"), 16384)
        if _sha(data) != receipt_sha256:
            raise ValueError("Overlay receipt changed.")
        receipt = json.loads(data)
        fields = {
            "schemaVersion",
            "assetId",
            "kind",
            "width",
            "height",
            "spriteSha256",
            "sourceSha256",
            "text",
        }
        if not isinstance(receipt, dict) or type(receipt.get("schemaVersion")) is not int:
            raise ValueError("Invalid overlay receipt schema.")
        preset = None
        if receipt["schemaVersion"] == 2:
            fields.add("preset")
            preset = receipt.get("preset")
            if receipt.get("kind") != "text" or not isinstance(preset, str):
                raise ValueError("Invalid overlay text preset.")
        elif receipt["schemaVersion"] == 3:
            if receipt.get("kind") != "image":
                raise ValueError("Expected a GIF image.")
        elif receipt["schemaVersion"] != 1:
            raise ValueError("Unknown overlay receipt schema.")
        if set(receipt) != fields:
            raise ValueError("Invalid overlay receipt fields.")
        gif = receipt["schemaVersion"] == 3
        path = _safe(directory / ("sprite.gif" if gif else "sprite.png"))
        raw = read_bounded(path, MAX_PNG_BYTES)
        dimensions = _gif(raw) if gif else _png(raw)
        text = receipt["text"]
        if receipt["kind"] == "text":
            source = _text_source(text, preset)
        elif receipt["kind"] == "image" and text is None:
            source = raw
        else:
            raise ValueError("Invalid overlay kind.")
        if (
            receipt["assetId"] != asset_id
            or dimensions != (receipt["width"], receipt["height"])
            or _sha(raw) != receipt["spriteSha256"]
            or _sha(source) != receipt["sourceSha256"]
        ):
            raise ValueError("Overlay bytes or metadata changed.")
        return OverlayAsset(
            asset_id,
            receipt_sha256,
            receipt["kind"],
            *dimensions,
            path,
            text,
            receipt["spriteSha256"],
            preset,
        )


def resolve_overlay_assets(
    library: OverlayAssetLibrary, overlays: CreationOverlays
) -> tuple[OverlayAsset, ...]:
    assets = tuple(library.resolve(i.asset_id, i.asset_receipt_sha256) for i in overlays.items)
    for item, asset in zip(overlays.items, assets, strict=True):
        if asset.preset == "game-slide" and item.end_frame - item.start_frame < 5:
            raise ValueError("左滑游戏名至少需要 5 帧，短镜头请使用普通游戏名条。")
        if item.kind != asset.kind or item.text != asset.text:
            raise ValueError("Overlay text or kind differs from its asset receipt.")
    validate_asset_budget(
        overlays,
        tuple(
            OverlayAssetMetadata(
                a.asset_id, a.receipt_sha256, a.path.stat().st_size, a.width, a.height
            )
            for a in assets
        ),
    )
    return assets
