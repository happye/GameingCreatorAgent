"""Local asset registration and source-bound overlay selection validation."""

import asyncio
import base64
from typing import Any
from urllib.parse import urlencode

from gamingcreator.domain.creation_overlays import CreationOverlays
from gamingcreator.infrastructure.overlay_assets import (
    MAX_PNG_BYTES,
    OverlayAsset,
    OverlayAssetLibrary,
    resolve_overlay_assets,
)


def public_asset(asset: OverlayAsset) -> dict[str, Any]:
    return {
        **asset.public(),
        **({"animated": True} if asset.path.suffix == ".gif" else {}),
        **({"preset": asset.preset} if asset.preset is not None else {}),
        "imageUrl": f"/api/creation/overlay-assets/{asset.asset_id}/image?"
        + urlencode({"receipt": asset.receipt_sha256}),
    }


def register_asset(library: OverlayAssetLibrary, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Expected an overlay asset request.")
    if value.get("kind") == "text":
        if set(value) == {"kind", "text"}:
            return public_asset(asyncio.run(library.register_text(value["text"])))
        if set(value) == {"kind", "text", "preset"} and isinstance(value["preset"], str):
            return public_asset(
                asyncio.run(library.register_text(value["text"], preset=value["preset"]))
            )
        raise ValueError("Unexpected overlay text fields.")
    if value.get("kind") != "image" or set(value) != {"kind", "fileName", "dataBase64"}:
        raise ValueError("Unexpected overlay asset fields.")
    name, encoded = value["fileName"], value["dataBase64"]
    if not isinstance(name, str) or not 1 <= len(name) <= 255:
        raise ValueError("Expected a bounded filename.")
    if not isinstance(encoded, str) or len(encoded) > ((MAX_PNG_BYTES + 2) // 3) * 4:
        raise ValueError("Overlay image exceeds the byte budget.")
    try:
        raw = base64.b64decode(encoded, validate=True)
    except (ValueError, UnicodeError) as error:
        raise ValueError("Expected a base64 PNG or GIF.") from error
    if name.lower().endswith(".gif"):
        return public_asset(asyncio.run(library.register_gif(raw)))
    return public_asset(asyncio.run(library.register_png(raw, name)))


def resolve_assets(
    library: OverlayAssetLibrary, overlays: CreationOverlays
) -> tuple[OverlayAsset, ...]:
    return resolve_overlay_assets(library, overlays)


def resolve_selection(
    library: OverlayAssetLibrary,
    request: dict[str, Any],
    inherited: CreationOverlays,
    total_frames: int,
) -> CreationOverlays:
    overlays = (
        CreationOverlays.from_json(request["overlays"]) if "overlays" in request else inherited
    )
    overlays.validate_duration(total_frames)
    resolve_assets(library, overlays)
    return overlays
