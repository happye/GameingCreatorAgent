"""Conservative local evidence checks, not sentiment analysis or video understanding."""

import re

# A later assertion may be true after an earlier denial, even without punctuation.
_SPLIT = re.compile(r"[，,；;。！？!?\n]|(?:但是?|然而|不过|随后|接着|而后|却)")
_BEFORE = re.compile(
    r"没(?:有)?|未(?!来)|无法|不(?!断|停|时)|并非|无(?!敌|限|伤|效操作|清晰游戏内容)|"
    r"看不到|可能|不确定|疑似|似乎|预告|即将|将于|将在|计划|未来|敬请期待|"
    r"(?<!\d)[零0０]\s*(?:次|个)\s*$"
)
_AFTER = re.compile(
    r"""^\s*["”」』']?\s*(?:(?:数(?:量)?|次数|画面|功能|模式|操作|释放|特效)\s*)?"""
    # A coordinated list needs a collective qualifier, e.g. “战斗和击杀均为零次”.
    r"(?:(?:[、和与或及][^、和与或及]{1,8}){1,6}[均都皆])?"
    r"(?:也|都|均|皆|并|还|尚|暂时?|目前|已)*\s*"
    r"(?:失败|未|没有|不存在|不可用|不可见|不支持|不开放|不开启|禁用|下线|关闭|(?:(?:仅|只)(?:为|是|在)?)?预告|"
    r"即将|将在|将于|预计|计划|未来|敬请期待|"
    r"[：:=]?\s*(?:为|是)?\s*[零0０](?!\d))"
)
_UNCERTAIN = re.compile(r"没有|未(?!来)|不曾|疑似|可能|无法|并非|不是|或|似乎|没被|不确定")


def clauses(text: str) -> list[str]:
    return [part for part in _SPLIT.split(text) if part.strip()]


def denied(text: str, start: int, end: int) -> bool:
    """Check one bounded mention including list qualifiers, preserving the saved quote."""
    before = _SPLIT.split(text[max(0, start - 24) : start])[-1]
    after = _SPLIT.split(text[end : end + 32], maxsplit=1)[0]
    # A broad pattern such as “主播…欢呼” can include the denial itself.
    return bool(_UNCERTAIN.search(text[start:end]) or _BEFORE.search(before) or _AFTER.match(after))
