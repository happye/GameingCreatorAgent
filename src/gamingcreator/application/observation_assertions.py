"""Conservative local checks for explicitly denied observations, not sentiment analysis."""

import re

# Only neighboring terms qualify. An unrelated negative in another clause must
# not erase a positive observation, and "10 次" does not mean "0 次".
_BEFORE = re.compile(
    r"(?:(?:没(?:有)?|未(?:曾|能)?|无法|不(?:曾|能)?|并非|无)"
    r"\s*(?:见到?|看到|听到|出现|显示|发生|进行|发现|有人|人|成功|触发|获得|完成|支持|提供|具备|包含|开启|允许)?"
    r"\s*(?:任何|明显的?|相关的?|有效的?)?|(?<!\d)[零0０]\s*(?:次|个)?)\s*$"
)
_AFTER = re.compile(
    r"\s*(?:失败|未(?:发生|出现|成功|触发)|"
    r"(?:数(?:量)?|次数)?\s*[：:=]?\s*(?:为|是)?\s*[零0０](?!\d)|"
    r"(?:功能|模式)?\s*(?:暂时?|尚)?(?:不可用|未开启|未开放|不支持|已禁用))"
)


def denied(text: str, start: int, end: int) -> bool:
    """Check an exact mention without changing offsets or the saved source quote."""
    return bool(_BEFORE.search(text[max(0, start - 24) : start]) or _AFTER.match(text, end))
