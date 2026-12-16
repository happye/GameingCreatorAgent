"""One-sentence brief → structured brief fields, by local rules (P019; no model, no network).

Only what the sentence states is returned; everything else stays as the user set it. The
whole sentence becomes the objective so nothing the user wrote is lost.
"""

from __future__ import annotations

import re
from fractions import Fraction

MAX_CHARS = 500
TYPES = (
    ("guide", ("攻略", "教程", "通关", "教学", "怎么打")),
    ("highlight", ("高光", "集锦", "精彩", "名场面")),
    ("commentary", ("解说",)),
    ("live_cut", ("实况", "精剪", "直播切片")),
    ("campaign", ("活动", "投稿", "征稿", "参赛")),
    ("ad", ("广告", "买量", "推广", "宣传片")),
    ("feature_showcase", ("玩法", "展示", "介绍", "安利", "试玩")),
)
PLATFORMS = (
    ("bilibili", ("b站", "哔哩", "bilibili")),
    ("douyin", ("抖音", "douyin")),
    ("kuaishou", ("快手", "kuaishou")),
    ("xiaohongshu", ("小红书", "红书")),
)
PLATFORM_ALIASES = {alias: (name, aliases[0]) for name, aliases in PLATFORMS for alias in aliases}
_PLATFORM_NAME = "|".join(PLATFORM_ALIASES)
_PLATFORM_LIST = (
    rf"(?:{_PLATFORM_NAME})(?:\s*(?:、|和|与|及|或者|或|以及|/)\s*(?:{_PLATFORM_NAME}))*"
)
_POST = r"(?:发布|发|投放|投|上传|上|同步|加|选|做)(?:到|至|给)?"
_NEGATE = r"(?:不要|别|不用|不需(?:要)?|不想|禁止|不)(?:再)?"
_NO_POST = rf"(?:{_NEGATE}\s*(?:把(?:视频|成片))?\s*{_POST}|{_NEGATE}|排除|去掉|取消)"
PLATFORM_MENTION = re.compile(
    rf"(?:(?P<negative>{_NO_POST})|(?P<only>只(?:要|{_POST})))?"
    rf"\s*(?P<names>{_PLATFORM_LIST})"
    rf"(?P<after>\s*(?:都|也|就)?{_NO_POST}(?=\s*(?:了|[，,。；;！!？?、]|$)))?"
)
DIGITS = {
    "零": 0,
    "一": 1,
    "二": 2,
    "两": 2,
    "三": 3,
    "四": 4,
    "五": 5,
    "六": 6,
    "七": 7,
    "八": 8,
    "九": 9,
}
AUDIENCES = (
    "新玩家",
    "老玩家",
    "新手",
    "萌新",
    "小白",
    "硬核玩家",
    "休闲玩家",
    "粉丝",
    "路人",
    "玩家",
)


def _number(token: str) -> Fraction | None:
    if re.fullmatch(r"\d+(?:\.\d+)?", token):
        return Fraction(token)
    if token == "半":
        return Fraction(1, 2)
    if not re.fullmatch(r"[零一二两三四五六七八九十百]+", token):
        return None
    total, current = 0, 0
    for char in token:
        if char == "百":
            total, current = total + (current or 1) * 100, 0
        elif char == "十":
            total, current = total + (current or 1) * 10, 0
        else:
            current = DIGITS[char]
    return Fraction(total + current)


_AMOUNT = r"(?:\d+(?:\.\d+)?|[零一二两三四五六七八九十百]+)"
_LENGTH = re.compile(
    rf"(?P<minutes>{_AMOUNT}|半)\s*(?:分钟|分(?!数|辨率|割|析)|min)"
    rf"(?:\s*(?:(?P<half>半)|(?P<extra>{_AMOUNT})\s*(?:秒|s\b)"
    rf"|(?P<short>\d{{1,2}})(?![\d.a-z]|帧|个|条|段|张|分)))?"
    rf"|(?P<seconds>{_AMOUNT})\s*(?:秒|s\b)"
    r"|(?<![\d.])(?P<clock>\d{1,4}[:：][0-5]\d)(?![\d:：]|\.\d)",
    re.I,
)
_LOCAL = re.compile(
    rf"(?:第\s*{_AMOUNT}\s*(?:个)?(?:镜头?|段|场)|开头|开场|片头|片尾|结尾|最后|镜头|片段|每段"
    r"|字幕|口播|旁白|过场动画|转场|前|后|第|原片|素材|时间码|从|比分|比例|画幅|不要|别用|不用)"
    r"\s*(?:只|各|约|用|要|留|给|保留|加入|加上|加|放|插入|显示|时长|持续|控制在|最多|至少|不超过"
    r"|缩短|减去|剪掉|减少|延长|增加|压到|剪到|改成|改为|为|：|:|\s)*$"
)
_DELTA = re.compile(r"(?:缩短|剪短|减去|减少|延长|增加|短|长)\s*(?:了|约|大约)?\s*$")
_TOTAL = re.compile(
    r"(?:全片|整片|总长|总时长|成片|全长|时长)\s*(?:控制在|改为|改成|为|约|：|:|\s)*$"
)
_RANGE = r"(?:至|到|或者|或|[-~～—–])"
_SOURCE_END = re.compile(
    rf"^\s*(?:{_RANGE}\s*{_AMOUNT}|处|起剪|开始|结束|时刻|之后|之前|位置|附近|比例|画幅)"
)


def _read_length(match: re.Match[str], prefix: str) -> int | None:
    if match["clock"]:
        minutes, seconds = map(int, re.split(r"[:：]", match["clock"]))
        if (minutes, seconds) == (9, 16) and not _TOTAL.search(prefix):
            return None  # A common vertical aspect ratio, not an implicit 556-second target.
        return minutes * 60 + seconds
    if match["short"] and int(match["short"]) >= 60:
        return None
    total = (_number(match["minutes"] or "0") or 0) * 60
    rest = match["seconds"] or match["extra"] or match["short"] or "0"
    total += 30 if match["half"] else (_number(rest) or 0)
    return int(total)


def _duration(text: str, notes: list[str]) -> int | None:
    # Only adjacent units form one duration. A shot constraint is not an output length.
    explicit: set[int] = set()
    possible: set[int] = set()
    for match in _LENGTH.finditer(text):
        prefix = text[: match.start()]
        suffix = text[match.end() :]
        if _LOCAL.search(prefix) or _SOURCE_END.search(suffix):
            continue
        if _DELTA.search(prefix) and not _TOTAL.search(prefix):
            continue
        if re.match(r"\s*(?:的)?(?:片头|片尾|开头|开场|结尾|转场|字幕)", suffix):
            continue
        if re.search(rf"{_AMOUNT}(?:秒|分钟|分)?\s*{_RANGE}\s*$", prefix):
            continue
        if match["clock"] and (
            re.search(
                r"(?:\d[:：]|今晚|明晚|今早|早上|上午|中午|下午|晚上|凌晨|定时|北京时间)\s*$",
                prefix,
            )
            or re.match(r"\s*(?:发布|发出|上线|开播|投稿|上传)", suffix)
        ):
            continue  # Neither a scheduled time nor the tail of HH:MM:SS is a duration.
        total = _read_length(match, prefix)
        if total is not None:
            if re.search(r"(?:改为|改成)\s*$", prefix):
                explicit.clear()
                possible.clear()
            (explicit if _TOTAL.search(prefix) else possible).add(total)
    lengths = explicit or possible
    if len(lengths) > 1:
        notes.append("有多个可能的时长，保留原秒数，请核对")
    if len(lengths) != 1:
        return None
    seconds = lengths.pop()
    return seconds if 1 <= seconds <= 86400 else None


def platform_choices(sentence: str) -> tuple[dict[str, str], set[str], bool]:
    selected: dict[str, str] = {}
    excluded: set[str] = set()
    text = re.sub(r"b\s+站", "b站", sentence.casefold())
    ambiguous = False
    for group in PLATFORM_MENTION.finditer(text):
        if re.search(r"(?:讲|介绍|讨论)\s*$", text[: group.start()]):
            continue
        correction = group["only"] or re.search(
            rf"(?:改为|改成|改)\s*(?:{_POST})?\s*$", text[: group.start()]
        )
        if correction:
            selected.clear()
            ambiguous = False
        negative = group["negative"] or group["after"]
        if not negative and "或" in group["names"]:
            ambiguous = True
        for alias in re.findall(_PLATFORM_NAME, group["names"]):
            name, label = PLATFORM_ALIASES[alias]
            if negative:
                selected.pop(name, None)
                excluded.add(name)
            else:
                if name in excluded and not correction:
                    ambiguous = True
                excluded.discard(name)
                selected[name] = label
    return selected, excluded, ambiguous


# Collect every directive separately. Mask only the matched topic spans for type detection:
# a later positive mention of the same word must survive an earlier exclusion.
_TOPIC_MARKER = re.compile(
    r"(?P<negative>不要(?:再)?(?:包含|讲|放|有)?|别放|别讲|不能讲|排除|去掉)"
    r"|要有|要讲|包含|突出|重点(?:讲|放)?|带上|必须有|一定要有|必须讲|必讲"
)
_NOT_A_TOPIC = re.compile(
    r"^(?:发|发布|投|做|给|面向|时长|不要|别|排除|去掉|只发|改发|要做|剪成|\d+\s*(?:秒|分))"
    r"|^(?:保留|把第|第.+[镜段]|(?:开头|结尾|片头|片尾|最后).*[分秒]|改成|改为)"
    r"|b\s*站|抖音|快手|小红书|bilibili|哔哩|douyin|kuaishou",
    re.I,
)
_REJECT_TYPE = re.compile(
    rf"{_NEGATE}\s*(?:做|剪|做成|剪成)?\s*(?:个|一个)?\s*(?:"
    + "|".join(word for _, words in TYPES for word in words)
    + r")"
)


def _topics(sentence: str) -> tuple[list[str], list[str], str]:
    topics: list[str] = []
    excluded: list[str] = []
    typed = list(sentence)
    markers = list(_TOPIC_MARKER.finditer(sentence))
    for index, marker in enumerate(markers):
        end = markers[index + 1].start() if index + 1 < len(markers) else len(sentence)
        tail = sentence[marker.end() : end]
        negative = bool(marker["negative"])
        separator = r"[，,。；;！!？?]" if negative else r"[。；;！!？?]"
        segment = re.split(separator, tail, maxsplit=1)[0].replace("以及", "、、")
        target = excluded if negative else topics
        for token in re.finditer(r"[^、，,和与及跟/]+", segment):
            part = token.group().strip(" 的")
            if not part or part in {"但", "但是", "并且", "同时"}:
                continue
            if _NOT_A_TOPIC.search(part) or _LENGTH.match(part):
                break
            start = marker.end() + token.start()
            typed[start : start + len(token.group())] = " " * len(token.group())
            if part not in target:
                target.append(part)
    return topics[:10], excluded[:10], _REJECT_TYPE.sub("", "".join(typed)).casefold()


def _game(sentence: str, games: object) -> str | None:
    marked = re.search(r"《([^》]{1,100})》", sentence)
    if marked:
        return marked.group(1).strip()
    # Without 《》, the longest known game name of this project that the sentence mentions.
    known = (
        [g.strip() for g in games if isinstance(g, str) and g.strip()]
        if isinstance(games, list)
        else []
    )
    found = [g for g in known if g in sentence]
    return max(found, key=len) if found else None


def _corrected_format(typed: str) -> str:
    # A corrected format supersedes the earlier one. A platform-only correction
    # or a change to a single shot does not change the type of the whole video.
    for correction in reversed(list(re.finditer(r"(?:改成|改为)\s*", typed))):
        tail = typed[correction.end() :]
        length = _LENGTH.match(tail)
        revised = tail[length.end() :].lstrip() if length else tail
        if _LOCAL.search(typed[: correction.start()]):
            continue
        corrected = next((words[0] for _, words in TYPES if revised.startswith(words)), None)
        if corrected:
            return corrected
    return typed


def parse_brief_sentence(text: object, games: object = None) -> dict[str, object]:
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_CHARS:
        raise ValueError("请输入1–500字的一句话需求。")
    sentence = re.sub(r"\s+", " ", text.strip())
    fields: dict[str, object] = {"objective": sentence}
    notes: list[str] = []
    if game := _game(sentence, games):
        fields["game"] = game
        notes.append(f"游戏：{game}")
    topics, exclude, typed = _topics(sentence)
    if (seconds := _duration(sentence, notes)) is not None:
        fields["targetDuration"] = seconds
        notes.append(f"时长：{seconds} 秒")
    typed = _corrected_format(typed)
    for value, words in TYPES:
        if any(word in typed for word in words):
            fields["contentType"] = value
            notes.append(f"类型：{words[0]}")
            break
    platforms, excluded, ambiguous = platform_choices(sentence)
    if ambiguous:
        fields["platformConflict"] = True
        notes.append("目标平台有备选或冲突，请明确要发的平台")
    elif platforms:
        fields["platform"] = next(iter(platforms))
        if len(platforms) > 1:
            fields["platforms"] = list(platforms)
        notes.append(f"平台：{'、'.join(platforms.values())}")
    elif excluded:
        fields["excludedPlatforms"] = sorted(excluded)
        notes.append("只指定了不发的平台，请核对目标平台")
    if topics:
        fields["mandatoryTopics"] = topics
        notes.append(f"必须主题：{'、'.join(topics)}")
    if exclude:
        fields["exclude"] = exclude
        notes.append(f"排除：{'、'.join(exclude)}")
    audience = re.search(r"(?:给|面向|适合)(" + "|".join(AUDIENCES) + ")", sentence)
    if audience:
        fields["audience"] = audience.group(1)
        notes.append(f"观众：{fields['audience']}")
    return {
        "schemaVersion": "brief-sentence-v1",
        "parser": "rule-v1",
        "fields": fields,
        "recognized": notes,
    }
