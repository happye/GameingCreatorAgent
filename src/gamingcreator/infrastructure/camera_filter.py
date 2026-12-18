"""Apply motion on a single normalised clip, before joins and captions."""

from gamingcreator.domain.camera import Camera


def camera_filter(effect: Camera | None, width: int, height: int, fps: int) -> str:
    if not effect:
        return ""
    t = f"clip((in-{effect.start})/{max(1, effect.end - effect.start - 1)},0,1)"
    active = f"between(in,{effect.start},{effect.end - 1})"
    x, y = effect.x / 100, effect.y / 100

    def zoom(z: str, focus: str, vertical: float = y) -> str:
        return (
            f"zoompan=z='{z}':x='clip(iw*({focus})-iw/zoom/2,0,iw-iw/zoom)'"
            f":y='clip(ih*{vertical}-ih/zoom/2,0,ih-ih/zoom)':d=1:s={width}x{height}:fps={fps}"
        )

    if effect.kind in ("push", "pull", "pan"):
        amount = {"push": t, "pull": f"(1-{t})", "pan": "1"}[effect.kind]
        # End the pan on the selected focus. Start at the opposite edge of its travel.
        focus = (
            f"{0.59 if x < 0.5 else 0.41}*(1-{t})+{min(0.59, max(0.41, x))}*{t}"
            if effect.kind == "pan"
            else str(x)
        )
        return "," + zoom(f"1+0.22*{amount}*{active}", focus)
    w, h = (max(2, v * effect.size // 200 * 2) for v in (width, height))
    left, top = (
        max(0, min(v - s, int(v * p - s / 2) // 2 * 2))
        for v, s, p in ((width, w, x), (height, h, y))
    )
    blur = effect.kind == "isolate"
    bg = f"gblur=sigma=12:enable='between(n,{effect.start},{effect.end - 1})'" if blur else "null"
    fg = "null" if blur else zoom("1.7", str(x + (0.5 - x) / 1.7), y + (0.5 - y) / 1.7)
    return (
        f",split[back][front];[back]{bg}[bg];[front]{fg},crop={w}:{h}:{left}:{top}[fg];"
        f"[bg][fg]overlay={left}:{top}:enable='between(n,{effect.start},{effect.end - 1})'"
    )
