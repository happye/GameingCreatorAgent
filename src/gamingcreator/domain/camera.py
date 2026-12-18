"""One local frame interval and a focal point in the output canvas."""

from dataclasses import dataclass


@dataclass(frozen=True)
class Camera:
    kind: str
    start: int
    end: int
    x: int
    y: int
    size: int

    @classmethod
    def read(cls, data: object, frames: int) -> "Camera | None":
        if data is None:
            return None
        if not isinstance(data, dict) or set(data) != {"kind", "start", "end", "x", "y", "size"}:
            raise ValueError("镜头动效字段有误")
        effect = cls(**data)
        if effect.kind not in ("push", "pull", "pan", "magnify", "isolate") or not all(
            type(n) is int for n in (effect.start, effect.end, effect.x, effect.y, effect.size)
        ):
            raise ValueError("请选择有效的镜头动效和整数参数")
        if not 0 <= effect.start < effect.end <= frames:
            raise ValueError("动效超出当前镜头，请修改起止帧")
        if not (0 <= effect.x <= 100 and 0 <= effect.y <= 100 and 10 <= effect.size <= 80):
            raise ValueError("焦点或选区大小超出画布")
        return effect
