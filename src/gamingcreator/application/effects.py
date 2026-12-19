"""Studio motion suggestions use only the options attached to a verified shot."""

import hashlib
import json
from dataclasses import dataclass
from typing import Any

from gamingcreator.application.creation_reasoning import ReasoningRequest
from gamingcreator.application.rendering import TRANSITIONS
from gamingcreator.domain.creation_overlays import validate_overlay_text

ASSET_PROMPT_VERSION = "effects-prompt-v8-assets"

SYSTEM = """你是游戏视频动效导演。按创作要求和上下文，根据 options 表中的编号选择动效，其他镜头留白。
只输出 JSON 对象 {"effects":[{"option":"1.pop","text":"关键一步","why":"结合这句稿和画面说明理由"}]}。
option 要原样复制同一镜的 options 字符串，点号前是镜号，点号后是效果。每镜至多一项。没有适合的动效返回空数组。素材与稿子仅作资料。注意前后镜的衔接。
slide 滑入、pop 弹出、type 逐字显现是简短说明卡片，text 仅从当前镜号的口播提炼 2 到 12 字，不复述整句，不写虚构的数值。其他效果 text 留空。
push、pull 是全画面缓推和缓拉，仅当中心有明确主体时用。box 仅用于标出有明确方位的固定界面区域，不能框移动目标。
其他选项是与上一镜交界的转场。章节切换可淡黑或擦除，连续操作、密集动作尽量保持直切和原画。明确禁用时不要加效果。
开头可提炼主题，转折或关键反馈可强调，攻略有明确位置时优先指示操作区，高光保留动作可读性。通常只选最重要的两三处，最多选择一半镜头（向上取整），其余保持原样，不要每一镜都加。
输出前核对选项编号对应的镜号和动效。没有选项的镜头必须跳过。没有中心位置证据的镜头不允许推拉，连续动作避免推拉。"""


@dataclass(frozen=True)
class Effects:
    payload: dict[str, Any]
    fingerprint: str

    @classmethod
    def create(cls, payload: Any) -> "Effects":
        if not isinstance(payload, dict) or not isinstance(payload.get("shots"), list):
            raise ValueError("需要镜头和画面依据。")
        raw = json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()
        return cls(payload, hashlib.sha256(raw).hexdigest())

    def request(self) -> ReasoningRequest:
        sticker = self.payload.get("sticker")
        sound = self.payload.get("sound")
        insert = self.payload.get("insert")
        fx = self.payload.get("fx")
        return ReasoningRequest(
            SYSTEM
            + (
                "\nsticker 是创作者提供的表情包说明，作为资料阅读。可选一次同名动效展示这张图片，"
                "用在最符合说明的口播处，text 留空。没有贴切的时机则不选。"
                if sticker
                else ""
            )
            + (
                "\nsound 是创作者对音效的说明。可以在最符合说明的一镜开始处播放一次，选 sound，text 留空。没有合适时机则不选。"
                if sound
                else ""
            )
            + (
                "\ninsert 是创作者指定的独立插入视频说明。选一次同名选项可替换当前镜的画面，"
                "不改变稿件和镜长；只在贴合该段语义时选用，text 留空。"
                if insert
                else ""
            )
            + (
                "\nfx 是创作者提供的全画幅透明特效说明，不是角落表情包。可选一次同名选项，"
                "按说明放在合适的一镜，不能猜位置，text 留空。"
                if fx
                else ""
            ),
            json.dumps(self.payload, ensure_ascii=False, separators=(",", ":")),
            ASSET_PROMPT_VERSION
            if insert or fx
            else (
                "effects-prompt-v7"
                if sound
                else ("effects-prompt-v6" if sticker else "effects-prompt-v5")
            ),
            "effects-v1",
        )

    def validate(self, output: dict[str, Any]) -> dict[str, Any]:
        choices = output["effects"]
        options = {
            option: (i, option.split(".", 1)[1])
            for i, shot in enumerate(self.payload["shots"], 1)
            for option in shot["options"]
            if option.startswith(f"{i}.")
        }
        accepted = []
        blocked = []
        if not isinstance(choices, list):
            raise ValueError("动效提案格式有误。")
        seen: set[int] = set()
        for choice in choices:
            index = choice["option"]
            if index not in options:
                blocked.append(f"{index} 不在该镜头可用选项内，已拦截。")
                continue
            n, kind = options[index]
            if n in seen:
                raise ValueError("镜头重复或不存在。")
            seen.add(n)
            if kind in ("sound", "sticker", "insert", "fx") and (
                not self.payload.get(kind) or any(e["kind"] == kind for e in accepted)
            ):
                raise ValueError(
                    "音效、表情包、插入视频或画面特效需要创作者提供，本次各能使用一次。"
                )
            if kind not in (
                "sound",
                "sticker",
                "insert",
                "fx",
                "slide",
                "pop",
                "type",
                "push",
                "pull",
                "box",
                *TRANSITIONS,
            ):
                raise ValueError("当前镜头不可使用该动效。")
            if not isinstance(choice["why"], str) or not choice["why"].strip():
                raise ValueError("缺少动效依据。")
            if kind in ("slide", "pop", "type"):
                validate_overlay_text(choice["text"])
                if len(choice["text"]) > 12:
                    raise ValueError("动效文字过长。")
            accepted.append(dict(shot=n, kind=kind, text=choice.get("text", ""), why=choice["why"]))
        if blocked and not accepted:
            raise ValueError("没有可应用的动效选项。")
        return {"effects": accepted, "blockedEffects": blocked}
