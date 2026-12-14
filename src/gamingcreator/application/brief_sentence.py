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
_PLATFORM_LIST = rf"(?:{_PLATFORM_NAME})(?:\s*(?:、|和|与|及|或|以及|/)\s*(?:{_PLATFORM_NAME}))*"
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
    r"(?:开头|开场|片头|片尾|结尾|最后|镜头|片段|每段|每个镜头|转场|前|后|第|原片|素材|时间码|从|比分|比例|画幅)"
    r"\s*(?:只|各|约|用|要|留|给|保留|加入|加上|加|放|插入|时长|持续|控制在|最多|至少|为|：|:|\s)*$"
)
_TOTAL = re.compile(r"(?:全片|整片|总长|总时长|成片|全长|时长)\s*(?:控制在|为|约|：|:|\s)*$")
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
            (explicit if _TOTAL.search(prefix) else possible).add(total)
    lengths = explicit or possible
    if len(lengths) > 1:
        notes.append("有多个可能的时长，保留原秒数，请核对")
    if len(lengths) != 1:
        return None
    seconds = lengths.pop()
    return seconds if 1 <= seconds <= 86400 else None


def _platforms(sentence: str) -> tuple[dict[str, str], set[str]]:
    selected: dict[str, str] = {}
    excluded: set[str] = set()
    text = re.sub(r"b\s+站", "b站", sentence.casefold())
    for group in PLATFORM_MENTION.finditer(text):
        if group["only"]:
            selected.clear()
        for alias in re.findall(_PLATFORM_NAME, group["names"]):
            name, label = PLATFORM_ALIASES[alias]
            if group["negative"] or group["after"]:
                selected.pop(name, None)
                excluded.add(name)
            else:
                excluded.discard(name)
                selected[name] = label
    return selected, excluded


# A list item that is really another instruction ("要有Boss战，发B站") ends the list.
_NOT_A_TOPIC = re.compile(
    r"^(?:发|发布|投|做|给|面向|时长|不要|别|排除|去掉|\d+\s*(?:秒|分))|b站|抖音|快手|小红书", re.I
)


def _items(match: re.Match[str] | None) -> list[str]:
    if match is None:
        return []
    items = []
    for part in re.split(r"[、，,和与及跟/]|以及", match.group(1)):
        part = part.strip(" 的")
        if not part:
            continue
        if _NOT_A_TOPIC.search(part):
            break
        items.append(part)
    return items[:10]


TOPIC_CLAUSE = r"(?:要有|包含|突出|重点(?:讲|放)?|带上|必须有|一定要有)([^。；;！!？?]+)"
EXCLUDE_CLAUSE = r"(?:不要|别放|排除|去掉)([^，,。；;！!？?]+)"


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


def parse_brief_sentence(text: object, games: object = None) -> dict[str, object]:
    if not isinstance(text, str) or not text.strip() or len(text) > MAX_CHARS:
        raise ValueError("请输入1–500字的一句话需求。")
    sentence = re.sub(r"\s+", " ", text.strip())
    fields: dict[str, object] = {"objective": sentence}
    notes: list[str] = []
    if game := _game(sentence, games):
        fields["game"] = game
        notes.append(f"游戏：{game}")
    topics = _items(re.search(TOPIC_CLAUSE, sentence))
    exclude = _items(re.search(EXCLUDE_CLAUSE, sentence))
    # Words inside the topic/exclusion lists ("技能解说") must not decide the video type.
    typed = sentence
    for item in topics + exclude:
        typed = typed.replace(item, "")
    typed = typed.casefold()
    if (seconds := _duration(sentence, notes)) is not None:
        fields["targetDuration"] = seconds
        notes.append(f"时长：{seconds} 秒")
    for value, words in TYPES:
        if any(word in typed for word in words):
            fields["contentType"] = value
            notes.append(f"类型：{words[0]}")
            break
    platforms, excluded = _platforms(sentence)
    if platforms:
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
