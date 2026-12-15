"""Output-frame overlay composition; input indices follow all soundtrack inputs."""

from gamingcreator.domain.creation_overlays import (
    CreationOverlays,
    OverlayItem,
    overlay_pixel_geometry,
)
from gamingcreator.infrastructure.overlay_assets import OverlayAsset


def slide_strip(
    item: OverlayItem,
    asset: OverlayAsset,
    fps: int,
    x: int,
    width: int,
    height: int,
    start: int,
) -> tuple[int, str]:
    """Shift an RGBA strip using crop's zero-based n, not overlay's x-expression clock.

    The incoming card's right edge travels from 0 to x+width with quadratic ease-out.
    Both movie and ProRes use this exact filter, with global and layer-local starts.
    """
    if asset.preset != "game-slide":
        return x, ""
    duration = item.end_frame - item.start_frame
    if duration < 5:
        raise ValueError("左滑游戏名至少需要 5 帧，短镜头请使用普通游戏名条。")
    if type(fps) is not int or fps <= 0:
        raise ValueError("图层需要有效的帧率。")
    frames = min((duration - 1) // 2, max(2, (3 * fps + 5) // 10))
    right = x + width
    offset = f"floor({right}*pow(clip({frames}-(n-{start}),0,{frames}),2)/{frames**2}+0.5)"
    return 0, (
        f"format=rgba,pad={2 * right}:{height}:{x}:0:color=black@0,"
        f"crop={right}:{height}:x='{offset}':y=0:exact=1"
    )


def overlay_filters(
    overlays: CreationOverlays,
    assets: tuple[OverlayAsset, ...],
    first_input: int,
    frames: int,
    fps: int,
    width: int,
    height: int,
    prefix: str,
    suffix: str,
) -> tuple[list[str], str]:
    overlays.validate_duration(frames)
    inputs: list[str] = []
    filters = [f"[0:v:0]{prefix}[overlay-base]"]
    base = "overlay-base"
    for index, (item, asset) in enumerate(zip(overlays.items, assets, strict=True)):
        x, y, w, h = overlay_pixel_geometry(item, width, height, asset.width, asset.height)
        inputs.extend(
            [
                "-protocol_whitelist",
                "file",
                "-loop",
                "1",
                "-framerate",
                str(fps),
                "-i",
                str(asset.path),
            ]
        )
        sprite = (
            f"[{first_input + index}:v:0]format=rgba,scale={w}:{h},"
            f"trim=end_frame={frames},settb=expr=1/{fps},setpts=N"
        )
        if item.fade_in_frames:
            sprite += (
                f",fade=t=in:start_frame={item.start_frame}:nb_frames={item.fade_in_frames}:alpha=1"
            )
        if item.fade_out_frames:
            sprite += (
                f",fade=t=out:start_frame={item.end_frame - item.fade_out_frames}:"
                f"nb_frames={item.fade_out_frames}:alpha=1"
            )
        x, motion = slide_strip(item, asset, fps, x, w, h, item.start_frame)
        if motion:
            sprite += "," + motion
        filters.append(sprite + f"[sprite-{index}]")
        output = f"layer-{index}"
        filters.append(
            f"[{base}][sprite-{index}]overlay=x={x}:y={y}:format=rgb:"
            f"enable='gte(n,{item.start_frame})*lt(n,{item.end_frame})':"
            f"eof_action=pass[{output}]"
        )
        base = output
    filters.append(f"[{base}]{suffix.lstrip(',') or 'null'}[overlay-video]")
    return inputs, ";".join(filters)
