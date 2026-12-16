"""Deterministic evidence-backed lexical and local semantic clip retrieval."""

import hashlib
import json
import math
import re
import struct
import unicodedata
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import datetime
from functools import lru_cache
from itertools import repeat
from operator import mul, truediv
from typing import Literal

from gamingcreator.application.observation_text import display_facts
from gamingcreator.application.providers import (
    CancellationContext,
    EmbeddingProvider,
    EmbeddingRequest,
    InvocationMetadata,
    ProviderStatus,
)
from gamingcreator.application.storage import (
    RunStatus,
    StoredRun,
    StoredTimeline,
    TimelineStore,
)
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.domain.models import Embedding, EvidenceReference
from gamingcreator.domain.time import SourceInstant, SourceRange

RetrievalMode = Literal["lexical", "semantic", "hybrid"]
RETRIEVAL_VERSION = "bm25-e5-rrf-v7"
PROJECT_RETRIEVAL_VERSION = RETRIEVAL_VERSION + "-project-v1"
# Ranking signals only — never calibrated probabilities or acceptance claims.
SCORE_KINDS = frozenset({"bm25", "cosine", "rrf-bm25-cosine"})
RETRIEVAL_MODES = frozenset({"lexical", "semantic", "hybrid"})
RETRIEVAL_VERSION_PREFIX = "bm25-e5-rrf-v"
LEXICAL_EVIDENCE_CHANNELS = frozenset({"positive_text", "mechanic_tags", "mixed"})
FACTS_PROJECTION_VERSIONS = frozenset({"legacy-frame-alias-neutral-v1"})
DETAIL_RETRIEVAL_MANIFEST_VERSIONS = frozenset(
    {"saved-detail-text-v1", "saved-detail-text-v2", "saved-detail-text-v3"}
)
DETAIL_REFINEMENT_PROFILES = frozenset({"v1", "v2", "v3", "v4", "v5"})
DETAIL_RETRIEVAL_SOURCE_KEYS = (
    "mediaId",
    "sourceSha256",
    "durationUs",
    "configHash",
    "pipelineHash",
    "pipelineVersion",
)
ABSTENTION_REASONS = frozenset(
    {
        "empty_query",
        "no_searchable_documents",
        "no_positive_action_evidence",
        "semantic_ambiguity_without_lexical_anchor",
    }
)
# Keys that must never claim acceptance / human pass on search projections.
SEARCH_DOCUMENT_FORBIDDEN_CLAIM_KEYS = frozenset(
    {
        "formalAcceptancePassed",
        "humanLabels",
        "clearedGaps",
        "gapsCleared",
        "acceptancePassed",
    }
)
_STOP_WORDS = frozenset(
    # "avatar" is a real UI/portrait query term against Chinese 头像 observations — keep it searchable.
    "a an and are at character characters clip find for from game gameplay in is me of on player please show the to video with".split()
)
_CHINESE_FILLER = (
    "帮我找到",
    "帮我找",
    "请找到",
    "请找",
    "的视频片段",
    "的片段",
    "视频中",
    "展示",
    "片段",
    "找出",
    "角色",
    "玩家",
    "游戏",
)
# English mechanic words share no characters with Chinese observable facts.
# Longer words come first so a shorter stem does not also match inside them.
_CROSS_LINGUAL_TERMS = (
    ("attacking", "攻击"),
    ("attackers", "攻击"),
    ("attacker", "攻击"),
    ("attacks", "攻击"),
    ("attack", "攻击"),
    ("fighters", "战斗"),
    ("fighter", "战斗"),
    ("fighting", "战斗"),
    ("fights", "战斗"),
    ("fight", "战斗"),
    ("combat", "战斗"),
    ("dueling", "对战"),
    ("duels", "对战"),
    ("duel", "对战"),
    ("brawling", "打架"),
    ("brawls", "打架"),
    ("brawl", "打架"),
    ("walking", "移动"),
    ("walked", "移动"),
    ("walks", "移动"),
    ("walk", "移动"),
    ("running", "移动"),
    ("runners", "移动"),
    ("runner", "移动"),
    ("runs", "移动"),
    ("ran", "移动"),
    ("healing", "治疗"),
    ("healed", "治疗"),
    ("heals", "治疗"),
    ("heal", "治疗"),
    ("damaging", "伤害"),
    ("damages", "伤害"),
    ("damage", "伤害"),
    ("casting", "释放"),
    ("casts", "释放"),
    ("cast", "释放"),
    ("skills", "技能"),
    ("skill", "技能"),
    ("exploding", "爆炸"),
    ("exploded", "爆炸"),
    ("explodes", "爆炸"),
    ("explosion", "爆炸"),
    ("explode", "爆炸"),
    ("countdowns", "倒计时"),
    ("countdown", "倒计时"),
    ("timers", "计时"),
    ("timer", "计时"),
    ("scoreboards", "比分"),
    ("scoreboard", "比分"),
    ("scores", "比分"),
    ("score", "比分"),
    ("beams", "光束"),
    ("beam", "光束"),
    ("avatars", "头像"),
    ("avatar", "头像"),
    ("icons", "图标"),
    ("icon", "图标"),
    ("vfx", "特效"),
    ("fx", "特效"),
    ("glowing", "光效"),
    ("glows", "光效"),
    ("glow", "光效"),
    ("healthbars", "血条"),
    ("healthbar", "血条"),
    ("hp", "血条"),
    ("buildings", "建筑"),
    ("building", "建筑"),
    ("arenas", "场地"),
    ("arena", "场地"),
    ("fields", "场地"),
    ("field", "场地"),
    ("grasses", "草地"),
    ("grass", "草地"),
    ("covers", "掩体"),
    ("cover", "掩体"),
    ("platforms", "平台"),
    ("platform", "平台"),
    ("smoking", "烟雾"),
    ("smokes", "烟雾"),
    ("smoke", "烟雾"),
    ("landings", "落地"),
    ("landing", "落地"),
    ("landed", "落地"),
    ("lands", "落地"),
    # Bare "land" omitted — too many non-game senses (homeland, inland, …).
    ("castles", "城堡"),
    ("castle", "城堡"),
    ("bleachers", "看台"),
    ("bleacher", "看台"),
    ("grandstands", "看台"),
    ("grandstand", "看台"),
    # Bare stand/stands omitted — too many non-seating senses.
    ("flashing", "闪光"),
    ("flashes", "闪光"),
    ("flash", "闪光"),
    ("trajectories", "轨迹"),
    ("trajectory", "轨迹"),
    ("trails", "轨迹"),
    ("trail", "轨迹"),
    ("rising", "升起"),
    ("rises", "升起"),
    # Bare "rose" omitted — flower / past-tense collision.
    ("shields", "护罩"),
    ("shield", "护罩"),
    ("barriers", "护罩"),
    ("barrier", "护罩"),
    ("floating", "悬浮"),
    ("floated", "悬浮"),
    ("floats", "悬浮"),
    ("hovering", "悬浮"),
    ("hovers", "悬浮"),
    ("hover", "悬浮"),
    # Bare "float" omitted — too many non-scene senses.
    ("staircases", "阶梯"),
    ("staircase", "阶梯"),
    ("stairs", "阶梯"),
    ("stair", "阶梯"),
    ("ladders", "阶梯"),
    ("ladder", "阶梯"),
    ("hugging", "拥抱"),
    ("hugged", "拥抱"),
    ("hugs", "拥抱"),
    ("hug", "拥抱"),
    ("embracing", "拥抱"),
    ("embraces", "拥抱"),
    ("embrace", "拥抱"),
    ("rings", "圆环"),
    ("ring", "圆环"),
    ("notes", "音符"),
    ("note", "音符"),
    ("collecting", "收集"),
    ("collected", "收集"),
    ("collects", "收集"),
    ("collect", "收集"),
    ("mounting", "骑乘"),
    ("mounted", "骑乘"),
    ("mounts", "骑乘"),
    ("mount", "骑乘"),
    ("riding", "骑乘"),
    ("ridden", "骑乘"),
    ("rides", "骑乘"),
    ("ride", "骑乘"),
    ("cutscenes", "过场"),
    ("cutscene", "过场"),
    ("cinematics", "过场"),
    ("cinematic", "过场"),
    ("scrolling", "滚动"),
    ("scrolled", "滚动"),
    ("scrolls", "滚动"),
    ("scroll", "滚动"),
    # Bare "roll" omitted — dice/roll-call noise.
    ("shockwaves", "冲击波"),
    ("shockwave", "冲击波"),
    ("overheads", "俯视"),
    ("overhead", "俯视"),
    ("topdowns", "俯视"),
    ("topdown", "俯视"),
    ("buttons", "按钮"),
    ("button", "按钮"),
    ("maps", "地图"),
    ("map", "地图"),
    ("sandy", "沙地"),
    ("sands", "沙地"),
    ("sand", "沙地"),
    ("waters", "水域"),
    ("water", "水域"),
    ("glitches", "失真"),
    ("glitch", "失真"),
    ("distortions", "扭曲"),
    ("distortion", "扭曲"),
    ("pillars", "石柱"),
    ("pillar", "石柱"),
    ("titles", "标题"),
    ("title", "标题"),
    ("transitions", "转场"),
    ("transition", "转场"),
    ("logos", "标志"),
    ("logo", "标志"),
)
# A small explicit-language guard, not a language model. Apply this only to
# positive action queries; passage identities follow the observation projection.
_ACTION_TERMS = {
    "jump": ("跳跃", "跳起", "起跳", "jump", "jumps", "jumping", "jumped"),
    "shoot": ("射击", "开枪", "开火", "shoot", "shoots", "shooting", "fired", "fires"),
    "attack": (
        "攻击",
        "attack",
        "attacks",
        "attacking",
        "attacked",
        "attacker",
        "attackers",
    ),
    "fight": (
        "战斗",
        "打斗",
        "打架",
        "对战",
        "团战",
        "交战",
        "交锋",
        "fight",
        "fights",
        "fighting",
        "fighter",
        "fighters",
        "combat",
        "duel",
        "duels",
        "dueling",
        "brawl",
        "brawls",
        "brawling",
    ),
    "interact": (
        "交互",
        "互动",
        "interact",
        "interacts",
        "interacting",
        "interacted",
        "interaction",
        "interactions",
    ),
    "move": (
        "移动",
        "行走",
        "走动",
        "位移",
        "奔跑",
        "迈步",
        "move",
        "moves",
        "moving",
        "movement",
        "walk",
        "walks",
        "walking",
        "walked",
        # Avoid bare "run" — collides with run-id tokens like run-0.
        "running",
        "runs",
        "ran",
        "runner",
        "runners",
    ),
    "cast": (
        "释放",
        "施放",
        "施法",
        "技能",
        "cast",
        "casts",
        "casting",
        "skill",
        "skills",
    ),
}
_ACTION_BY_TERM = {term: action for action, terms in _ACTION_TERMS.items() for term in terms}
_ACTION_PATTERN = (
    "(?:"
    + "|".join(
        rf"(?<![a-z0-9_]){re.escape(term)}(?![a-z0-9_])" if term.isascii() else re.escape(term)
        for term in sorted(_ACTION_BY_TERM, key=len, reverse=True)
    )
    + ")"
)
_ACTION_MENTION = re.compile(_ACTION_PATTERN)
_CHINESE_ACTION_ITEM = _ACTION_PATTERN + r"(?:动作|行为|迹象)?"
_EXPLICIT_DENIAL = re.compile(
    r"(?:未观察到|未见|没有|无)(?:(?:明确|明显|可见|实际|任何)的?)*"
    r"(?:(?:玩家角色|玩家|角色)(?:正在|进行)?)?"
    + _CHINESE_ACTION_ITEM
    + r"(?:\s*(?:、|，|,|和|或|与|以及|及)\s*"
    + _CHINESE_ACTION_ITEM
    + r")*"
    + r"|\b(?:no(?:\s+evidence\s+of)?|without|(?:do|does|did)\s+not|"
    r"(?:do|does|did)n't|not)\s+"
    r"(?:(?:clear|visible|obvious|actual|any|clearly|visibly)\s+)*"
    + _ACTION_PATTERN
    + r"(?:(?:,\s*(?:(?:or|and)\s+)?|\s+(?:or|and)\s+)"
    + _ACTION_PATTERN
    + r")*"
)
_UNCERTAIN_DENIAL_PREFIX = re.compile(
    r"(?:可能|或许|也许|似乎|不确定(?:是否)?|无法确认(?:是否)?|不能确认(?:是否)?|"
    r"无法确定(?:是否)?|不能确定(?:是否)?|不知道(?:是否)?|"
    r"并非|并不是|不是|不一定|未必|\b(?:maybe|possibly|perhaps|not|never|"
    r"unclear whether|unclear if|cannot confirm|may be|might be))(?:并|也|仍|还)?\s*$|"
    r"(?:是否|有)\s*$"
)
# Known game-title brands that embed the English token "jump" without naming
# a gameplay jump. Neutralize only these frozen phrases before lexical scoring
# and action-denial scans so title cards do not rank as jump evidence (TD004).
_TITLE_BRAND_ACTION_NOISE = re.compile(
    r"jump\s*assemble|jump\s*force|jump\s*parade|jump\s*明星大乱斗|"
    r"少年\s*jump\s*正版授权|周刊\s*少年\s*jump|weekly\s*(?:shonen\s*)?jump",
    re.IGNORECASE,
)


_UI_SCENE_ACTION_NOISE = re.compile(
    r"对战场景|战斗界面|多人对战|战斗模式|对战模式|"
    r"大乱斗\s*[（(]\s*单人\s*[/／]\s*双人\s*[）)]|"
    r"battle\s*(?:ui|interface|screen|mode)|versus\s*mode|fight\s*scene",
    re.IGNORECASE,
)


def _neutralize_ui_scene_labels(text: str) -> str:
    """Replace frozen UI/layout collocations that embed fight vocabulary."""
    return _UI_SCENE_ACTION_NOISE.sub("uiscene", text)


# Place labels that share 死亡 with Boss-armor queries (TD004 demo-phase0 false friend).
_BOSS_PLACE_NAME_NOISE = re.compile(
    r"死亡森林|死亡沙漠|死亡峡谷|死亡谷|death\s*forest|dead\s*forest",
    re.IGNORECASE,
)


def _neutralize_boss_place_labels(text: str) -> str:
    """Replace place-name chrome so 死亡森林 does not satisfy 死亡铠甲 queries."""
    return _BOSS_PLACE_NAME_NOISE.sub("placename", text)


def _neutralize_title_brands(text: str) -> str:
    """Replace frozen title brands, UI scene labels, and Boss place-name chrome.

    Leaves real jump/跳跃 and free-standing 战斗／交战／对战 observations untouched.
    """
    text = _TITLE_BRAND_ACTION_NOISE.sub("titlebrand", text)
    text = _neutralize_ui_scene_labels(text)
    return _neutralize_boss_place_labels(text)


_NEGATIVE_QUERY_INTENT = re.compile(
    r"没有|未见|未观察到|无|不|避免|禁止|排除|不要|"
    r"\b(?:no|not|without|avoid|exclude|excluding|except|never)\b|\b(?:do|does|did)n't\b"
)


@dataclass(frozen=True, slots=True)
class CandidateClip:
    candidate_id: str
    event_id: str | None
    media_id: str
    source_range: SourceRange
    score: float
    score_kind: str
    evidence_ids: tuple[str, ...]
    observable_facts: tuple[str, ...]
    why: str
    # Where query-action tokens live: positive_text / mechanic_tags / mixed.
    # None when the query has no recognized action. Ranking signal only.
    lexical_evidence: str | None = None


@dataclass(frozen=True, slots=True)
class CandidateSource:
    candidate_id: str
    event_id: str | None
    media_id: str
    source_range: SourceRange
    evidence_ids: tuple[str, ...]
    observable_facts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class CandidateText:
    candidate_id: str
    facts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class SemanticFacet:
    facet_id: str
    candidate_id: str
    facts: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class RetrievalSupplement:
    snapshot_sha256: str
    candidates: tuple[CandidateText, ...]
    projection_version: str = "saved-detail-text-v1"
    semantic_facets: tuple[SemanticFacet, ...] = ()


@dataclass(frozen=True, slots=True)
class SearchResult:
    run_id: str
    query: str
    mode: RetrievalMode
    candidates: tuple[CandidateClip, ...]
    embedding_metadata: InvocationMetadata | None = None
    retrieval_version: str = RETRIEVAL_VERSION
    min_similarity: float = 0.80
    min_semantic_margin: float = 0.02
    abstention_reason: str | None = None
    event_embeddings: tuple[Embedding, ...] = ()
    semantic_detail_matches: tuple[tuple[str, str], ...] = ()
    lexical_detail_matches: tuple[tuple[str, str], ...] = ()
    # Ranking scores are signals only; never treat as calibrated probabilities.
    score_is_probability: bool = False


@dataclass(frozen=True, slots=True)
class ProjectCandidateClip:
    run_id: str
    clip: CandidateClip


@dataclass(frozen=True, slots=True)
class ProjectSearchResult:
    scope_id: str
    query: str
    mode: RetrievalMode
    sources: tuple[StoredRun, ...]
    candidates: tuple[ProjectCandidateClip, ...]
    embedding_metadata: InvocationMetadata | None
    min_similarity: float
    min_semantic_margin: float
    abstention_reason: str | None
    retrieval_version: str = PROJECT_RETRIEVAL_VERSION
    semantic_detail_matches: tuple[tuple[str, str], ...] = ()
    lexical_detail_matches: tuple[tuple[str, str], ...] = ()
    score_is_probability: bool = False


@dataclass(frozen=True, slots=True)
class _Document:
    identifier: str
    event_id: str | None
    media_id: str
    source_range: SourceRange
    evidence_ids: tuple[str, ...]
    facts: tuple[str, ...]
    tags: tuple[str, ...]
    text: str
    run_id: str
    source_identifier: str
    supplemental_facts: tuple[str, ...] = ()
    # Facts/transcripts only: used so bare mechanicTags cannot defeat denial guards (TD010).
    positive_text: str = ""

    @property
    def candidate_id(self) -> str:
        digest = hashlib.sha256(f"{self.run_id}:{self.source_identifier}".encode()).hexdigest()
        return "clip-" + digest[:24]


# Liberally painted theme tags that often mark UI chrome without action language
# in facts/transcripts (e.g. bare 战斗 on damage floaters, bare 角色移动).
# Tag-only hits for these actions are noise. Attack tag-only recall stays
# intentional (TD010); do not add "attack" here. Cast/skill bare
# 技能* tags without body 释放／技能 language are chrome.
_TAG_ONLY_NOISE_ACTIONS = frozenset({"fight", "move", "interact", "cast", "jump", "shoot"})


def _tag_only_action_noise_documents(
    documents: tuple[_Document, ...], query: str
) -> frozenset[str]:
    """Exclude clips whose only query-action evidence is a liberally painted mechanicTag.

    Lexical BM25 indexes `text` (facts + tags). For fight/move/interact/cast/jump/shoot
    queries, bare theme tags (战斗／跳跃／射击／交互／技能…) without matching language in
    positive_text are UI/theme chrome — not gameplay evidence. Attack tag-only recall
    remains (TD010).
    """
    folded_query = unicodedata.normalize("NFKC", query).casefold().replace("’", "'")
    if _NEGATIVE_QUERY_INTENT.search(folded_query):
        return frozenset()
    actions = {
        _ACTION_BY_TERM[match.group()]
        for match in _ACTION_MENTION.finditer(folded_query)
        if _ACTION_BY_TERM[match.group()] in _TAG_ONLY_NOISE_ACTIONS
    }
    if not actions:
        return frozenset()
    noisy: set[str] = set()
    for document in documents:
        positive = (
            unicodedata.normalize("NFKC", document.positive_text).casefold().replace("’", "'")
        )
        positive_actions = {
            _ACTION_BY_TERM[match.group()]
            for match in _ACTION_MENTION.finditer(positive)
            if _ACTION_BY_TERM[match.group()] in actions
        }
        if positive_actions:
            continue
        tag_blob = (
            unicodedata.normalize("NFKC", "\n".join(document.tags)).casefold().replace("’", "'")
        )
        tag_actions = {
            _ACTION_BY_TERM[match.group()]
            for match in _ACTION_MENTION.finditer(tag_blob)
            if _ACTION_BY_TERM[match.group()] in actions
        }
        if tag_actions:
            noisy.add(document.identifier)
    return frozenset(noisy)


_CUTSCENE_QUERY = re.compile(
    r"过场|\bcutscenes?\b|\bcinematics?\b",
    re.IGNORECASE,
)


def _cutscene_tag_only_noise_documents(
    documents: tuple[_Document, ...], query: str
) -> frozenset[str]:
    """Exclude title/logo cards whose only 过场／cutscene hit is a mechanicTag (TD004).

    Lexical BM25 indexes facts+tags. Demo title cards are liberally tagged 过场画面／
    过场动画 without saying 过场 in observable facts. Cross-lingual cutscene queries
    must still keep real fact evidence such as 「过场画面中出现…」.
    """
    folded_query = unicodedata.normalize("NFKC", query).casefold().replace("’", "'")
    if _NEGATIVE_QUERY_INTENT.search(folded_query):
        return frozenset()
    if not _CUTSCENE_QUERY.search(folded_query):
        return frozenset()
    noisy: set[str] = set()
    for document in documents:
        positive = unicodedata.normalize("NFKC", document.positive_text)
        if _CUTSCENE_QUERY.search(positive):
            continue
        tag_blob = unicodedata.normalize("NFKC", "\n".join(document.tags))
        if _CUTSCENE_QUERY.search(tag_blob):
            noisy.add(document.identifier)
    return frozenset(noisy)


def _action_lexical_evidence(document: _Document, query: str) -> str | None:
    """Classify where recognized query-action tokens appear (ranking transparency).

    Returns ``positive_text``, ``mechanic_tags``, ``mixed``, or ``None`` when the
    query carries no known action / has negative intent. Does not change scores.
    Attack tag-only recall stays reachable (TD010); fight/move/interact tag-only
    rows are excluded earlier and should not surface as ``mechanic_tags``.
    """
    folded_query = unicodedata.normalize("NFKC", query).casefold().replace("’", "'")
    if _NEGATIVE_QUERY_INTENT.search(folded_query):
        return None
    actions = {_ACTION_BY_TERM[match.group()] for match in _ACTION_MENTION.finditer(folded_query)}
    if not actions:
        return None
    positive = unicodedata.normalize("NFKC", document.positive_text).casefold().replace("’", "'")
    tag_blob = unicodedata.normalize("NFKC", "\n".join(document.tags)).casefold().replace("’", "'")
    in_positive = bool(
        {
            _ACTION_BY_TERM[match.group()]
            for match in _ACTION_MENTION.finditer(positive)
            if _ACTION_BY_TERM[match.group()] in actions
        }
    )
    in_tags = bool(
        {
            _ACTION_BY_TERM[match.group()]
            for match in _ACTION_MENTION.finditer(tag_blob)
            if _ACTION_BY_TERM[match.group()] in actions
        }
    )
    if in_positive and in_tags:
        return "mixed"
    if in_positive:
        return "positive_text"
    if in_tags:
        return "mechanic_tags"
    return None


# 「不存在…」 queries historically false-hit clips that only share 「存在」(TD004).
_EXISTENCE_ABSENCE_QUERY = re.compile(
    r"不存在|并不存在|\bnon[- ]?exist(?:ent|ence)?\b|\bdoes\s+not\s+exist\b|\bno\s+such\b",
    re.IGNORECASE,
)
_EXISTENCE_FALSE_FRIEND_TOKENS = frozenset({"存在"})


def _negative_query_weak_overlap_documents(
    documents: tuple[_Document, ...], query: str
) -> frozenset[str]:
    """Exclude clips whose only overlap with an absence query is the 存在 false friend.

    Narrow on purpose: does not invent general negative-query semantics (e.g.
    「没有shooting」 must not wipe Chinese 「没有…」 denial lines). Content
    overlap such as 星际／飞船 still keeps a clip.
    """
    folded_query = unicodedata.normalize("NFKC", query).casefold().replace("’", "'")
    if not _EXISTENCE_ABSENCE_QUERY.search(folded_query):
        return frozenset()
    query_terms = frozenset(_tokens(folded_query))
    if not query_terms:
        return frozenset()
    noisy: set[str] = set()
    for document in documents:
        doc_terms = frozenset(_tokens(_neutralize_title_brands(document.text)))
        overlap = query_terms & doc_terms
        if overlap and overlap <= _EXISTENCE_FALSE_FRIEND_TOKENS:
            noisy.add(document.identifier)
    return frozenset(noisy)


_SHOOT_PROXY_CHROME = re.compile(
    r"拿着枪|持枪|手里.*枪|手持.*枪|枪口|holding\s+a\s+gun|holds?\s+a\s+gun|"
    r"爆炸特效|爆炸效果|explosion\s*(?:vfx|fx|effect)?|特效",
    re.IGNORECASE,
)
_AUTOMOTIVE_QUERY = re.compile(
    r"汽车|车辆|轿车|卡车|货车|摩托|发动机|修理工|汽修|auto(?:motive)?|vehicle|engine\b|mechanic",
    re.IGNORECASE,
)
_REPAIR_QUERY = re.compile(r"维修|修理|拆卸|保养|repair|fix|overhaul", re.IGNORECASE)
_AUTOMOTIVE_DOC = re.compile(
    r"汽车|车辆|轿车|卡车|货车|摩托|发动机|汽修|轮胎|底盘|auto(?:motive)?|vehicle|engine\b|mechanic",
    re.IGNORECASE,
)
_REPAIR_DOC = re.compile(r"维修|修理|拆卸|保养|repair|fix|overhaul", re.IGNORECASE)


def _query_actions(query: str) -> set[str]:
    folded = unicodedata.normalize("NFKC", query).casefold().replace("’", "'")
    return {_ACTION_BY_TERM[match.group()] for match in _ACTION_MENTION.finditer(folded)}


def _positive_actions(text: str) -> set[str]:
    cleaned = (
        unicodedata.normalize("NFKC", _neutralize_title_brands(text)).casefold().replace("’", "'")
    )
    return {_ACTION_BY_TERM[match.group()] for match in _ACTION_MENTION.finditer(cleaned)}


def _shoot_proxy_noise_documents(documents: tuple[_Document, ...], query: str) -> frozenset[str]:
    """Exclude hold-gun / explosion chrome that is not shoot action evidence (TD004)."""
    folded_query = unicodedata.normalize("NFKC", query).casefold().replace("’", "'")
    if _NEGATIVE_QUERY_INTENT.search(folded_query):
        return frozenset()
    if "shoot" not in _query_actions(query):
        return frozenset()
    noisy: set[str] = set()
    for document in documents:
        positive = document.positive_text
        if "shoot" in _positive_actions(positive):
            continue
        if _SHOOT_PROXY_CHROME.search(positive):
            noisy.add(document.identifier)
    return frozenset(noisy)


def _automotive_repair_mismatch_documents(
    documents: tuple[_Document, ...], query: str
) -> frozenset[str]:
    """Exclude repair clips that lack automotive domain when the query is car-repair (TD004)."""
    folded = unicodedata.normalize("NFKC", query)
    if not (_AUTOMOTIVE_QUERY.search(folded) and _REPAIR_QUERY.search(folded)):
        return frozenset()
    noisy: set[str] = set()
    for document in documents:
        text = document.text
        if _REPAIR_DOC.search(text) and not _AUTOMOTIVE_DOC.search(text):
            noisy.add(document.identifier)
    return frozenset(noisy)


# Multi-condition Boss queries: require ≥2 facet hits (TD004).
_BOSS_FACET_PATTERNS = (
    re.compile(r"\bboss\b|首领", re.IGNORECASE),
    re.compile(r"领主|\blord\b", re.IGNORECASE),
    re.compile(r"铠甲|\barmou?r\b", re.IGNORECASE),
    re.compile(r"权杖|\bstaff\b|\bsceptre\b|\bscepter\b", re.IGNORECASE),
    re.compile(r"冲击波|\bshockwaves?\b", re.IGNORECASE),
    re.compile(r"恶魔|\bdemons?\b", re.IGNORECASE),
)


def _boss_query_facet_indexes(query: str) -> tuple[int, ...]:
    folded = unicodedata.normalize("NFKC", query)
    return tuple(
        index for index, pattern in enumerate(_BOSS_FACET_PATTERNS) if pattern.search(folded)
    )


def _boss_partial_match_noise_documents(
    documents: tuple[_Document, ...], query: str
) -> frozenset[str]:
    """Exclude clips that only satisfy one facet of a multi-condition Boss query.

    Requires an identity facet (Boss／领主／首领) plus another Boss facet so flavor
    words in ordinary action queries (armored demon + staff + jumping) are untouched.
    """
    facets = _boss_query_facet_indexes(query)
    # Indexes 0/1 are Boss／首领 and 领主／lord identity facets.
    if len(facets) < 2 or not any(index in facets for index in (0, 1)):
        return frozenset()
    noisy: set[str] = set()
    for document in documents:
        surface = _neutralize_title_brands(document.text)
        matched = sum(1 for index in facets if _BOSS_FACET_PATTERNS[index].search(surface))
        if matched < 2:
            noisy.add(document.identifier)
    return frozenset(noisy)


# Query trigger uses noun 铠甲／armor(s); adjective "armored" alone stays flavor for action queries.
_ARMOR_QUERY = re.compile(r"铠甲|\barmou?rs?\b", re.IGNORECASE)
_ARMOR_EVIDENCE = re.compile(r"铠甲|\barmou?red\b|\barmou?rs?\b", re.IGNORECASE)
_SHOCKWAVE_EVIDENCE = re.compile(r"冲击波|\bshockwaves?\b", re.IGNORECASE)
_BRAWL_MODE_TITLE = re.compile(
    r"大乱斗\s*[（(]\s*单人\s*[/／]\s*双人\s*[）)]",
    re.IGNORECASE,
)


def _armor_evidence_mismatch_documents(
    documents: tuple[_Document, ...], query: str
) -> frozenset[str]:
    """Exclude color/VFX-only clips when the query asks for armor (TD004)."""
    folded = unicodedata.normalize("NFKC", query)
    if not _ARMOR_QUERY.search(folded):
        return frozenset()
    noisy: set[str] = set()
    for document in documents:
        surface = _neutralize_title_brands(document.text)
        if not _ARMOR_EVIDENCE.search(surface):
            noisy.add(document.identifier)
    return frozenset(noisy)


def _shockwave_evidence_mismatch_documents(
    documents: tuple[_Document, ...], query: str
) -> frozenset[str]:
    """Exclude bare cast/skill releases when the query asks for a shockwave (TD004)."""
    folded = unicodedata.normalize("NFKC", query)
    if not _SHOCKWAVE_EVIDENCE.search(folded):
        return frozenset()
    noisy: set[str] = set()
    for document in documents:
        surface = _neutralize_title_brands(document.text)
        if not _SHOCKWAVE_EVIDENCE.search(surface):
            noisy.add(document.identifier)
    return frozenset(noisy)


def _brawl_mode_title_noise_documents(
    documents: tuple[_Document, ...], query: str
) -> frozenset[str]:
    """Exclude 大乱斗(单人/双人) mode-select chrome for jump queries (TD004)."""
    folded_query = unicodedata.normalize("NFKC", query).casefold().replace("’", "'")
    if _NEGATIVE_QUERY_INTENT.search(folded_query):
        return frozenset()
    if "jump" not in _query_actions(query):
        return frozenset()
    noisy: set[str] = set()
    for document in documents:
        positive = document.positive_text
        if not _BRAWL_MODE_TITLE.search(positive):
            continue
        if "jump" in _positive_actions(positive):
            continue
        noisy.add(document.identifier)
    return frozenset(noisy)


def _title_brand_action_noise_documents(
    documents: tuple[_Document, ...], query: str
) -> frozenset[str]:
    """Exclude clips whose only query-action mention is title-brand or UI chrome (TD004).

    Lexical scoring already neutralizes brands/UI labels. Semantic/hybrid can still
    rank a title card or 「对战场景」layout line highly. When neutralizing removes
    every matched query action from positive_text, the clip is surface noise — not
    gameplay evidence. Free-standing 交战／战斗 observations survive.
    """
    folded_query = unicodedata.normalize("NFKC", query).casefold().replace("’", "'")
    if _NEGATIVE_QUERY_INTENT.search(folded_query):
        return frozenset()
    actions = {_ACTION_BY_TERM[match.group()] for match in _ACTION_MENTION.finditer(folded_query)}
    if not actions:
        return frozenset()
    noisy: set[str] = set()
    for document in documents:
        original = (
            unicodedata.normalize("NFKC", document.positive_text).casefold().replace("’", "'")
        )
        cleaned = (
            unicodedata.normalize("NFKC", _neutralize_title_brands(document.positive_text))
            .casefold()
            .replace("’", "'")
        )
        original_actions = {
            _ACTION_BY_TERM[match.group()]
            for match in _ACTION_MENTION.finditer(original)
            if _ACTION_BY_TERM[match.group()] in actions
        }
        cleaned_actions = {
            _ACTION_BY_TERM[match.group()]
            for match in _ACTION_MENTION.finditer(cleaned)
            if _ACTION_BY_TERM[match.group()] in actions
        }
        if original_actions and not cleaned_actions:
            noisy.add(document.identifier)
    return frozenset(noisy)


def _fail(code: str, message: str) -> AppError:
    return AppError(code, message, ExitCode.INPUT)


def assert_search_result_contract(result: SearchResult) -> None:
    """Refuse ranking payloads that look like probabilities or unknown abstentions."""
    if result.score_is_probability is not False:
        raise _fail("retrieval.contract", "检索分数不是概率，不能标记为 score_is_probability。")
    if result.retrieval_version != RETRIEVAL_VERSION:
        raise _fail("retrieval.contract", "检索版本与合同不一致。")
    if result.mode not in RETRIEVAL_MODES:
        raise _fail("retrieval.contract", "检索 mode 无效。")
    if type(result.query) is not str:
        raise _fail("retrieval.contract", "检索 query 无效。")
    if type(result.run_id) is not str or not result.run_id:
        raise _fail("retrieval.contract", "检索 runId 无效。")
    if result.abstention_reason is not None and result.abstention_reason not in ABSTENTION_REASONS:
        raise _fail("retrieval.contract", "未知的检索弃权原因。")
    if result.abstention_reason is not None and result.candidates:
        raise _fail("retrieval.contract", "弃权结果不能同时带有候选。")
    seen_ids: set[str] = set()
    for item in result.candidates:
        if type(item.candidate_id) is not str or not item.candidate_id:
            raise _fail("retrieval.contract", "检索候选 candidateId 无效。")
        if item.candidate_id in seen_ids:
            raise _fail("retrieval.contract", "检索候选 candidateId 重复。")
        seen_ids.add(item.candidate_id)
        if type(item.media_id) is not str or not item.media_id:
            raise _fail("retrieval.contract", "检索候选 mediaId 无效。")
        if item.score_kind not in SCORE_KINDS:
            raise _fail("retrieval.contract", "未知的检索打分种类。")
        if "ranking signal, not probability" not in item.why:
            raise _fail("retrieval.contract", "候选缺少非概率声明。")
        if (
            item.lexical_evidence is not None
            and item.lexical_evidence not in LEXICAL_EVIDENCE_CHANNELS
        ):
            raise _fail("retrieval.contract", "未知的 lexicalEvidence 通道。")
        if not (item.source_range.start_us < item.source_range.end_us):
            raise _fail("retrieval.contract", "检索候选时间范围无效。")
        event_id = item.event_id
        # Transcript-only hits omit event_id (None). Empty string / wrong type still refuse.
        if event_id is not None and (type(event_id) is not str or not event_id):
            raise _fail("retrieval.contract", "检索候选 eventId 无效。")
        # Joint project search passes scope_id as run_id (project-…); event ids stay owned by source runs.
        if (
            type(event_id) is str
            and ":" in event_id
            and not result.run_id.startswith("project-")
            and not event_id.startswith(f"{result.run_id}:")
        ):
            raise _fail("retrieval.contract", "检索候选 eventId 不属于该任务。")
        if type(item.evidence_ids) is not tuple or any(
            type(evidence_id) is not str or not evidence_id for evidence_id in item.evidence_ids
        ):
            raise _fail("retrieval.contract", "检索候选 evidenceIds 无效。")
    _assert_search_embedding_metadata(
        result.mode,
        result.embedding_metadata,
        has_candidates=bool(result.candidates),
        scope="检索结果",
    )
    if type(result.min_similarity) not in {int, float}:
        raise _fail("retrieval.contract", "检索 min_similarity 无效。")
    if result.min_semantic_margin is not None and type(result.min_semantic_margin) not in {
        int,
        float,
    }:
        raise _fail("retrieval.contract", "检索 min_semantic_margin 无效。")


def assert_project_search_result_contract(result: ProjectSearchResult) -> None:
    """Refuse joint-corpus payloads that drop source identity or look like probabilities."""
    if result.score_is_probability is not False:
        raise _fail("retrieval.contract", "项目检索分数不是概率，不能标记为 score_is_probability。")
    if not (
        result.retrieval_version == PROJECT_RETRIEVAL_VERSION
        or result.retrieval_version.startswith(PROJECT_RETRIEVAL_VERSION + "-saved-details-")
    ):
        raise _fail("retrieval.contract", "项目检索版本与合同不一致。")
    if not result.scope_id.startswith("project-"):
        raise _fail("retrieval.contract", "项目检索 scope 标识无效。")
    if result.mode not in RETRIEVAL_MODES:
        raise _fail("retrieval.contract", "项目检索 mode 无效。")
    if type(result.query) is not str:
        raise _fail("retrieval.contract", "项目检索 query 无效。")
    if result.abstention_reason is not None and result.abstention_reason not in ABSTENTION_REASONS:
        raise _fail("retrieval.contract", "未知的项目检索弃权原因。")
    if result.abstention_reason is not None and result.candidates:
        raise _fail("retrieval.contract", "项目弃权结果不能同时带有候选。")
    source_ids = tuple(run.run_id for run in result.sources)
    if len(source_ids) != len(set(source_ids)):
        raise _fail("retrieval.contract", "项目检索源运行不能重复。")
    media_ids = tuple(run.asset.media_id for run in result.sources)
    if len(media_ids) != len(set(media_ids)):
        raise _fail("retrieval.contract", "项目检索源媒体不能重复。")
    source_shas = tuple(run.asset.sha256 for run in result.sources)
    if len(source_shas) != len(set(source_shas)):
        raise _fail("retrieval.contract", "项目检索源指纹不能重复。")
    sources_by_run = {run.run_id: run for run in result.sources}
    source_set = set(source_ids)
    seen_clips: set[str] = set()
    for row in result.candidates:
        if row.run_id not in source_set:
            raise _fail("retrieval.contract", "候选所属运行不在项目源列表中。")
        source = sources_by_run[row.run_id]
        item = row.clip
        if item.candidate_id in seen_clips:
            raise _fail("retrieval.contract", "项目检索候选标识重复。")
        seen_clips.add(item.candidate_id)
        if item.score_kind not in SCORE_KINDS:
            raise _fail("retrieval.contract", "未知的项目检索打分种类。")
        if "ranking signal, not probability" not in item.why:
            raise _fail("retrieval.contract", "项目候选缺少非概率声明。")
        if (
            item.lexical_evidence is not None
            and item.lexical_evidence not in LEXICAL_EVIDENCE_CHANNELS
        ):
            raise _fail("retrieval.contract", "未知的项目 lexicalEvidence 通道。")
        if type(item.media_id) is not str or not item.media_id:
            raise _fail("retrieval.contract", "项目候选 mediaId 无效。")
        if item.media_id != source.asset.media_id:
            raise _fail("retrieval.contract", "项目候选 mediaId 与源运行不一致。")
        event_id = item.event_id
        # Transcript-only hits omit event_id (None). Empty string / wrong type still refuse.
        if event_id is not None and (type(event_id) is not str or not event_id):
            raise _fail("retrieval.contract", "项目候选 eventId 无效。")
        if type(event_id) is str and ":" in event_id and not event_id.startswith(f"{row.run_id}:"):
            raise _fail("retrieval.contract", "项目候选 eventId 不属于源运行。")
        if not (item.source_range.start_us < item.source_range.end_us):
            raise _fail("retrieval.contract", "项目候选时间范围无效。")
    _assert_search_embedding_metadata(
        result.mode,
        result.embedding_metadata,
        has_candidates=bool(result.candidates),
        scope="项目检索结果",
    )
    if type(result.min_similarity) not in {int, float}:
        raise _fail("retrieval.contract", "项目检索 min_similarity 无效。")
    if result.min_semantic_margin is not None and type(result.min_semantic_margin) not in {
        int,
        float,
    }:
        raise _fail("retrieval.contract", "项目检索 min_semantic_margin 无效。")


def assert_candidate_sources_contract(sources: tuple[CandidateSource, ...]) -> None:
    """Refuse inventory projections that invent scores or break identity/time order."""
    seen: set[str] = set()
    previous_start = -1
    for item in sources:
        if type(item.candidate_id) is not str or not item.candidate_id:
            raise _fail("retrieval.contract", "候选清单标识无效。")
        if item.candidate_id in seen:
            raise _fail("retrieval.contract", "候选清单标识重复。")
        seen.add(item.candidate_id)
        if type(item.media_id) is not str or not item.media_id:
            raise _fail("retrieval.contract", "候选清单 mediaId 无效。")
        if not (item.source_range.start_us < item.source_range.end_us):
            raise _fail("retrieval.contract", "候选清单时间范围无效。")
        if item.source_range.start_us < previous_start:
            raise _fail("retrieval.contract", "候选清单未按源时间排序。")
        previous_start = item.source_range.start_us
        event_id = item.event_id
        if event_id is not None and (type(event_id) is not str or not event_id):
            raise _fail("retrieval.contract", "候选清单 eventId 无效。")
        if type(item.evidence_ids) is not tuple or any(
            type(evidence_id) is not str or not evidence_id for evidence_id in item.evidence_ids
        ):
            raise _fail("retrieval.contract", "候选清单 evidenceIds 无效。")
        if hasattr(item, "score") or hasattr(item, "score_kind"):
            raise _fail("retrieval.contract", "候选清单不能带有打分字段。")


def assert_search_document_contract(document: dict[str, object]) -> None:
    """Refuse CLI/API search JSON that looks like acceptance or unknown abstention."""
    if not isinstance(document, dict):
        raise _fail("retrieval.contract", "检索投影必须是对象。")
    if document.get("scoreIsProbability") is not False:
        raise _fail("retrieval.contract", "检索投影不能把分数标成概率。")
    abstention = document.get("abstentionReason")
    if abstention is not None and abstention not in ABSTENTION_REASONS:
        raise _fail("retrieval.contract", "检索投影弃权原因未知。")
    if "qualityGate" in document and document.get("qualityGate") is not None:
        raise _fail("retrieval.contract", "检索投影 qualityGate 必须为空。")
    for key in SEARCH_DOCUMENT_FORBIDDEN_CLAIM_KEYS:
        if key in document and document.get(key) is not None:
            raise _fail("retrieval.contract", f"检索投影不能声称 {key}。")
    candidates = document.get("candidates")
    if type(candidates) is not list:
        raise _fail("retrieval.contract", "检索投影候选必须是列表。")
    if abstention is not None and candidates:
        raise _fail("retrieval.contract", "弃权投影不能同时带有候选。")
    for index, row in enumerate(candidates, start=1):
        if not isinstance(row, dict):
            raise _fail("retrieval.contract", "检索投影候选无效。")
        if row.get("rank") != index:
            raise _fail("retrieval.contract", "检索投影候选 rank 必须从 1 连续编号。")
        candidate_id = row.get("candidateId")
        if type(candidate_id) is not str or not candidate_id:
            raise _fail("retrieval.contract", "检索投影候选 candidateId 无效。")
        media_id = row.get("mediaId")
        if type(media_id) is not str or not media_id:
            raise _fail("retrieval.contract", "检索投影候选 mediaId 无效。")
        if row.get("scoreKind") not in SCORE_KINDS:
            raise _fail("retrieval.contract", "检索投影候选 scoreKind 无效。")
        start_us = row.get("startUs")
        end_us = row.get("endUs")
        if type(start_us) is not int or type(end_us) is not int or not (start_us < end_us):
            raise _fail("retrieval.contract", "检索投影候选时间范围无效。")
        start_tc = row.get("startTimecode")
        end_tc = row.get("endTimecode")
        if type(start_tc) is not str or not start_tc or type(end_tc) is not str or not end_tc:
            raise _fail("retrieval.contract", "检索投影候选 timecode 无效。")
        why = row.get("why")
        if type(why) is not str or "ranking signal, not probability" not in why:
            raise _fail("retrieval.contract", "检索投影候选缺少非概率声明。")
        evidence = row.get("lexicalEvidence")
        if evidence is not None and evidence not in LEXICAL_EVIDENCE_CHANNELS:
            raise _fail("retrieval.contract", "检索投影 lexicalEvidence 未知。")


def _assert_search_embedding_metadata(
    mode: object,
    metadata: object,
    *,
    has_candidates: bool,
    scope: str,
) -> None:
    """Gate in-memory SearchResult／ProjectSearchResult embedding_metadata by mode.

    lexical must omit metadata. hybrid／semantic with candidates require it;
    empty abstention results may omit. When present, provider／requested_model／
    schema_version／attempt are required; actual_model if set must equal requested.
    """
    if mode == "lexical":
        if metadata is not None:
            raise _fail("retrieval.contract", f"{scope} lexical 不得带 embedding_metadata。")
        return
    if mode not in {"hybrid", "semantic"}:
        return
    if metadata is None:
        if has_candidates:
            raise _fail(
                "retrieval.contract", f"{scope} hybrid／semantic 候选结果缺少 embedding_metadata。"
            )
        return
    # Duck-typed to InvocationMetadata fields (avoid hard import cycles in asserts).
    provider = getattr(metadata, "provider", None)
    if type(provider) is not str or not provider:
        raise _fail("retrieval.contract", f"{scope} embedding_metadata.provider 无效。")
    requested = getattr(metadata, "requested_model", None)
    if type(requested) is not str or not requested:
        raise _fail("retrieval.contract", f"{scope} embedding_metadata.requested_model 无效。")
    actual = getattr(metadata, "actual_model", None)
    if actual is not None:
        if type(actual) is not str or not actual:
            raise _fail("retrieval.contract", f"{scope} embedding_metadata.actual_model 无效。")
        if actual != requested:
            raise _fail(
                "retrieval.contract",
                f"{scope} embedding_metadata.actual_model 与 requested_model 不一致。",
            )
    schema_version = getattr(metadata, "schema_version", None)
    if type(schema_version) is not str or not schema_version:
        raise _fail("retrieval.contract", f"{scope} embedding_metadata.schema_version 无效。")
    attempt = getattr(metadata, "attempt", None)
    if type(attempt) is not int or attempt < 1:
        raise _fail("retrieval.contract", f"{scope} embedding_metadata.attempt 无效。")


def _assert_retrieval_embedding_metadata(mode: object, embedding: object, *, scope: str) -> None:
    """Gate run/project search embedding execution metadata by retrieval mode.

    lexical must omit embedding; hybrid/semantic require provider／model／schema fields
    with actual_model == requested_model. Does not claim TD010 closeout.
    """
    if mode == "lexical":
        if embedding is not None:
            raise _fail("retrieval.contract", f"{scope} lexical 不得带 embedding。")
        return
    if mode not in {"hybrid", "semantic"}:
        return
    if type(embedding) is not dict:
        raise _fail("retrieval.contract", f"{scope} hybrid／semantic 缺少 embedding。")
    provider = embedding.get("provider")
    if type(provider) is not str or not provider:
        raise _fail("retrieval.contract", f"{scope} embedding.provider 无效。")
    requested = embedding.get("requested_model")
    actual = embedding.get("actual_model")
    if type(requested) is not str or not requested:
        raise _fail("retrieval.contract", f"{scope} embedding.requested_model 无效。")
    if type(actual) is not str or not actual:
        raise _fail("retrieval.contract", f"{scope} embedding.actual_model 无效。")
    if actual != requested:
        raise _fail(
            "retrieval.contract", f"{scope} embedding.actual_model 与 requested_model 不一致。"
        )
    schema_version = embedding.get("schema_version")
    if type(schema_version) is not str or not schema_version:
        raise _fail("retrieval.contract", f"{scope} embedding.schema_version 无效。")


def assert_run_search_document_contract(
    document: dict[str, object],
    *,
    expected_run_id: str | None = None,
) -> None:
    """Refuse single-run search JSON that drops run ownership or ranking contract."""
    assert_search_document_contract(document)
    if document.get("schemaVersion") != 1:
        raise _fail("retrieval.contract", "单任务检索投影 schemaVersion 无效。")
    run_id = document.get("runId")
    if type(run_id) is not str or not run_id:
        raise _fail("retrieval.contract", "单任务检索投影 runId 无效。")
    if expected_run_id is not None and run_id != expected_run_id:
        raise _fail("retrieval.contract", "单任务检索投影 runId 与路径不一致。")
    version = document.get("retrievalVersion")
    if type(version) is not str or not version.startswith(RETRIEVAL_VERSION_PREFIX):
        raise _fail("retrieval.contract", "单任务检索投影 retrievalVersion 无效。")
    if document.get("mode") not in RETRIEVAL_MODES:
        raise _fail("retrieval.contract", "单任务检索投影 mode 无效。")
    retrieval_id = document.get("retrievalId")
    if retrieval_id is not None and (
        type(retrieval_id) is not str or not re.fullmatch(r"[a-f0-9]{32}", retrieval_id)
    ):
        raise _fail("retrieval.contract", "单任务检索投影 retrievalId 无效。")
    query = document.get("query")
    if type(query) is not str:
        raise _fail("retrieval.contract", "单任务检索投影 query 无效。")
    candidates = document.get("candidates")
    assert type(candidates) is list
    for row in candidates:
        assert isinstance(row, dict)
        if row.get("scoreKind") not in SCORE_KINDS:
            raise _fail("retrieval.contract", "单任务检索投影 scoreKind 无效。")
        event_id = row.get("eventId")
        # Transcript-only hits legitimately omit eventId (None). Empty string / wrong type still refuse.
        if event_id is not None and (type(event_id) is not str or not event_id):
            raise _fail("retrieval.contract", "单任务检索投影候选 eventId 无效。")
        media_id = row.get("mediaId")
        if type(media_id) is not str or not media_id:
            raise _fail("retrieval.contract", "单任务检索投影候选 mediaId 无效。")
        if type(event_id) is str:
            # Persisted timelines use "{runId}:..."; synthetic unit fixtures may use bare ids.
            if ":" in event_id and not event_id.startswith(f"{run_id}:"):
                raise _fail("retrieval.contract", "单任务检索投影候选 eventId 不属于该任务。")
            # Owned timeline event ids are "{runId}:{mediaId}:..."; bare synthetic ids stay allowed.
            if ":" in event_id and not event_id.startswith(f"{run_id}:{media_id}:"):
                raise _fail("retrieval.contract", "单任务检索投影候选 eventId 与 mediaId 不一致。")
        why = row.get("why")
        if type(why) is not str or not why.strip():
            raise _fail("retrieval.contract", "单任务检索投影候选 why 无效。")
        folded_why = why.casefold()
        if "not probability" not in folded_why or "ranking signal" not in folded_why:
            raise _fail("retrieval.contract", "单任务检索投影候选 why 缺少 inert 打分声明。")
        start_tc = row.get("startTimecode")
        end_tc = row.get("endTimecode")
        if type(start_tc) is not str or not start_tc or type(end_tc) is not str or not end_tc:
            raise _fail("retrieval.contract", "单任务检索投影候选 timecode 无效。")
    _assert_retrieval_embedding_metadata(
        document.get("mode"), document.get("embedding"), scope="单任务检索投影"
    )
    elapsed_ms = document.get("elapsedMs")
    if type(elapsed_ms) is not int or elapsed_ms < 0:
        raise _fail("retrieval.contract", "单任务检索投影 elapsedMs 无效。")
    min_similarity = document.get("minSimilarity")
    if type(min_similarity) not in {int, float}:
        raise _fail("retrieval.contract", "单任务检索投影 minSimilarity 无效。")
    min_margin = document.get("minSemanticMargin")
    if min_margin is not None and type(min_margin) not in {int, float}:
        raise _fail("retrieval.contract", "单任务检索投影 minSemanticMargin 无效。")
    facts_projection_version = document.get("factsProjectionVersion")
    if facts_projection_version is not None:
        if (
            type(facts_projection_version) is not str
            or facts_projection_version not in FACTS_PROJECTION_VERSIONS
        ):
            raise _fail("retrieval.contract", "单任务检索投影 factsProjectionVersion 无效。")
    if document.get("qualityGate") is not None:
        raise _fail("retrieval.contract", "单任务检索投影不能声称 qualityGate。")


def assert_persisted_retrieval_contract(document: dict[str, object]) -> None:
    """Refuse load_retrieval envelopes whose SQLite hits drift from result_json."""
    if type(document) is not dict:
        raise _fail("retrieval.contract", "持久化检索信封必须是对象。")
    retrieval_id = document.get("retrievalId")
    if type(retrieval_id) is not str or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", retrieval_id):
        raise _fail("retrieval.contract", "持久化检索 retrievalId 无效。")
    run_id = document.get("runId")
    if type(run_id) is not str or not run_id:
        raise _fail("retrieval.contract", "持久化检索 runId 无效。")
    media_id = document.get("mediaId")
    if type(media_id) is not str or not media_id:
        raise _fail("retrieval.contract", "持久化检索 mediaId 无效。")
    query = document.get("query")
    if type(query) is not str:
        raise _fail("retrieval.contract", "持久化检索 query 无效。")
    query_hash = document.get("queryHash")
    if (
        type(query_hash) is not str
        or query_hash != hashlib.sha256(query.encode("utf-8")).hexdigest()
    ):
        raise _fail("retrieval.contract", "持久化检索 queryHash 不一致。")
    version = document.get("retrievalVersion")
    if type(version) is not str or not version.startswith(RETRIEVAL_VERSION_PREFIX):
        raise _fail("retrieval.contract", "持久化检索 retrievalVersion 无效。")
    result = document.get("result")
    if type(result) is not dict:
        raise _fail("retrieval.contract", "持久化检索 result 必须是对象。")
    assert_run_search_document_contract(result, expected_run_id=run_id)
    if result.get("runId") != run_id:
        raise _fail("retrieval.contract", "持久化检索 result.runId 不一致。")
    if result.get("query") != query:
        raise _fail("retrieval.contract", "持久化检索 result.query 不一致。")
    if result.get("retrievalVersion") != version:
        raise _fail("retrieval.contract", "持久化检索 result.retrievalVersion 不一致。")
    if result.get("mode") not in RETRIEVAL_MODES:
        raise _fail("retrieval.contract", "持久化检索 result.mode 无效。")
    if "elapsedMs" in document and document.get("elapsedMs") != result.get("elapsedMs"):
        raise _fail("retrieval.contract", "持久化检索 elapsedMs 与 result 不一致。")
    hits = document.get("hits")
    if type(hits) is not list:
        raise _fail("retrieval.contract", "持久化检索 hits 必须是列表。")
    candidates = result.get("candidates")
    assert type(candidates) is list
    if len(hits) != len(candidates):
        raise _fail("retrieval.contract", "持久化检索 hits 与 candidates 数量不一致。")
    for index, (hit, candidate) in enumerate(zip(hits, candidates, strict=True), start=1):
        if type(hit) is not dict or type(candidate) is not dict:
            raise _fail("retrieval.contract", "持久化检索命中行无效。")
        if hit.get("rank") != index or candidate.get("rank") != index:
            raise _fail("retrieval.contract", "持久化检索命中 rank 必须从 1 连续编号。")
        if hit.get("candidate_id") != candidate.get("candidateId"):
            raise _fail("retrieval.contract", "持久化检索命中 candidateId 不一致。")
        if hit.get("event_id") != candidate.get("eventId"):
            raise _fail("retrieval.contract", "持久化检索命中 eventId 不一致。")
        if hit.get("score_kind") != candidate.get("scoreKind"):
            raise _fail("retrieval.contract", "持久化检索命中 scoreKind 不一致。")
        try:
            if float(hit.get("score")) != float(candidate.get("score")):  # type: ignore[arg-type]
                raise _fail("retrieval.contract", "持久化检索命中 score 不一致。")
        except (TypeError, ValueError):
            raise _fail("retrieval.contract", "持久化检索命中 score 无效。") from None
        start_us = hit.get("start_us")
        end_us = hit.get("end_us")
        if type(start_us) is not int or type(end_us) is not int or not (start_us < end_us):
            raise _fail("retrieval.contract", "持久化检索命中时间范围无效。")
        if start_us != candidate.get("startUs") or end_us != candidate.get("endUs"):
            raise _fail("retrieval.contract", "持久化检索命中时间范围不一致。")
        hit_evidence = hit.get("evidence_ids")
        cand_evidence = candidate.get("evidenceIds")
        if type(cand_evidence) is not list:
            raise _fail("retrieval.contract", "持久化检索候选 evidenceIds 无效。")
        if tuple(hit_evidence or ()) != tuple(cand_evidence):
            raise _fail("retrieval.contract", "持久化检索命中 evidence 不一致。")
        if candidate.get("mediaId") != media_id:
            raise _fail("retrieval.contract", "持久化检索候选 mediaId 与信封不一致。")
    parameters = document.get("parameters")
    if type(parameters) is not dict:
        raise _fail("retrieval.contract", "持久化检索 parameters 必须是对象。")
    param_mode = parameters.get("mode")
    if param_mode not in RETRIEVAL_MODES:
        raise _fail("retrieval.contract", "持久化检索 parameters.mode 无效。")
    if param_mode != result.get("mode"):
        raise _fail("retrieval.contract", "持久化检索 parameters.mode 与 result 不一致。")
    top_k = parameters.get("topK")
    if type(top_k) is not int or top_k < 1:
        raise _fail("retrieval.contract", "持久化检索 parameters.topK 无效。")
    if len(candidates) > top_k:
        raise _fail("retrieval.contract", "持久化检索 candidates 超过 parameters.topK。")
    for key in ("minSimilarity", "minSemanticMargin", "abstentionReason"):
        if key in parameters and parameters.get(key) != result.get(key):
            raise _fail("retrieval.contract", f"持久化检索 parameters.{key} 与 result 不一致。")
    embedding_space = document.get("embeddingSpace")
    if embedding_space is None:
        if param_mode in {"hybrid", "semantic"}:
            raise _fail("retrieval.contract", "持久化检索 hybrid／semantic 缺少 embeddingSpace。")
    else:
        if type(embedding_space) is not dict:
            raise _fail("retrieval.contract", "持久化检索 embeddingSpace 必须是对象。")
        if param_mode == "lexical":
            raise _fail("retrieval.contract", "持久化检索 lexical 不得带 embeddingSpace。")
        dimension = embedding_space.get("dimension")
        if type(dimension) is not int or dimension < 1:
            raise _fail("retrieval.contract", "持久化检索 embeddingSpace.dimension 无效。")
        model = embedding_space.get("model")
        if type(model) is not str or not model:
            raise _fail("retrieval.contract", "持久化检索 embeddingSpace.model 无效。")
        if embedding_space.get("normalization") != "l2":
            raise _fail("retrieval.contract", "持久化检索 embeddingSpace.normalization 无效。")
        provider = embedding_space.get("provider")
        if type(provider) is not str or not provider:
            raise _fail("retrieval.contract", "持久化检索 embeddingSpace.provider 无效。")
        revision_scope = embedding_space.get("revision_scope")
        if type(revision_scope) is not str or not revision_scope:
            raise _fail("retrieval.contract", "持久化检索 embeddingSpace.revision_scope 无效。")
    created_at = document.get("createdAt")
    if type(created_at) is not str or not created_at:
        raise _fail("retrieval.contract", "持久化检索 createdAt 无效。")
    try:
        parsed = datetime.fromisoformat(created_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise _fail("retrieval.contract", "持久化检索 createdAt 无法解析。") from exc
    if parsed.tzinfo is None:
        raise _fail("retrieval.contract", "持久化检索 createdAt 缺少时区。")


def assert_project_search_document_contract(document: dict[str, object]) -> None:
    """Refuse joint-search JSON that drops source ownership or claims paid/acceptance work.

    When detailRetrieval is present, bind its version, profile, sources, counts, facets and
    snapshot digest to the same saved search so tampering is refused before any replay.
    """
    assert_search_document_contract(document)
    if document.get("schemaVersion") != "project-search-v1":
        raise _fail("retrieval.contract", "项目检索投影 schema 与合同不一致。")
    search_id = document.get("searchId")
    if type(search_id) is not str or not re.fullmatch(r"[a-f0-9]{32}", search_id):
        raise _fail("retrieval.contract", "项目检索 searchId 无效。")
    scope_id = document.get("scopeId")
    if type(scope_id) is not str or not scope_id.startswith("project-"):
        raise _fail("retrieval.contract", "项目检索 scopeId 无效。")
    version = document.get("retrievalVersion")
    if type(version) is not str or not (
        version == PROJECT_RETRIEVAL_VERSION
        or version.startswith(PROJECT_RETRIEVAL_VERSION + "-saved-details-")
    ):
        raise _fail("retrieval.contract", "项目检索版本与合同不一致。")
    if document.get("modelAnalysisCalls") != 0 or document.get("newReservations") != 0:
        raise _fail("retrieval.contract", "离线项目检索投影不能声称新的模型分析或预留。")
    if document.get("mode") not in RETRIEVAL_MODES:
        raise _fail("retrieval.contract", "项目检索投影 mode 无效。")
    query = document.get("query")
    if type(query) is not str:
        raise _fail("retrieval.contract", "项目检索投影 query 无效。")
    top_k = document.get("topK")
    if type(top_k) is not int or top_k < 1:
        raise _fail("retrieval.contract", "项目检索投影 topK 无效。")
    project_candidates = document.get("candidates")
    if type(project_candidates) is not list:
        raise _fail("retrieval.contract", "项目检索投影 candidates 必须是列表。")
    if len(project_candidates) > top_k:
        raise _fail("retrieval.contract", "项目检索投影 candidates 超过 topK。")
    sources = document.get("sources")
    if type(sources) is not list or not sources:
        raise _fail("retrieval.contract", "项目检索投影必须包含源运行列表。")
    source_ids: set[str] = set()
    sources_by_run: dict[str, dict[str, object]] = {}
    for source in sources:
        if not isinstance(source, dict):
            raise _fail("retrieval.contract", "项目检索源运行无效。")
        run_id = source.get("runId")
        if type(run_id) is not str or not run_id or run_id in source_ids:
            raise _fail("retrieval.contract", "项目检索源运行标识无效或重复。")
        media_id = source.get("mediaId")
        if type(media_id) is not str or not media_id:
            raise _fail("retrieval.contract", "项目检索源 mediaId 无效。")
        source_sha = source.get("sourceSha256")
        if type(source_sha) is not str or not re.fullmatch(r"[0-9a-f]{64}", source_sha):
            raise _fail("retrieval.contract", "项目检索源 sourceSha256 无效。")
        source_ids.add(run_id)
        sources_by_run[run_id] = source
    for row in project_candidates:
        if not isinstance(row, dict):
            raise _fail("retrieval.contract", "项目检索候选无效。")
        run_id = row.get("runId")
        if run_id not in source_ids:
            raise _fail("retrieval.contract", "项目检索候选所属运行不在源列表中。")
        source = sources_by_run[str(run_id)]
        if row.get("mediaId") != source.get("mediaId"):
            raise _fail("retrieval.contract", "项目检索候选 mediaId 与源运行不一致。")
        if row.get("sourceSha256") != source.get("sourceSha256"):
            raise _fail("retrieval.contract", "项目检索候选 sourceSha256 与源运行不一致。")
        event_id = row.get("eventId")
        # Transcript-only joint hits omit eventId (None). Empty string / wrong type still refuse.
        if event_id is not None and (type(event_id) is not str or not event_id):
            raise _fail("retrieval.contract", "项目检索候选 eventId 无效。")
        if type(event_id) is str:
            # Owned timelines use "{runId}:..."; bare synthetic fixtures may omit the colon.
            if ":" in event_id and not event_id.startswith(f"{run_id}:"):
                raise _fail("retrieval.contract", "项目检索候选 eventId 不属于源运行。")
        start_tc = row.get("startTimecode")
        end_tc = row.get("endTimecode")
        if type(start_tc) is not str or not start_tc or type(end_tc) is not str or not end_tc:
            raise _fail("retrieval.contract", "项目检索候选 timecode 无效。")
    _assert_retrieval_embedding_metadata(
        document.get("mode"), document.get("embedding"), scope="项目检索投影"
    )
    started_at = document.get("startedAt")
    if type(started_at) is not str or not started_at:
        raise _fail("retrieval.contract", "项目检索投影 startedAt 无效。")
    try:
        parsed_started = datetime.fromisoformat(started_at.replace("Z", "+00:00"))
    except ValueError as exc:
        raise _fail("retrieval.contract", "项目检索投影 startedAt 无法解析。") from exc
    if parsed_started.tzinfo is None:
        raise _fail("retrieval.contract", "项目检索投影 startedAt 缺少时区。")
    source_validation_ms = document.get("sourceValidationMs")
    if type(source_validation_ms) is not int or source_validation_ms < 0:
        raise _fail("retrieval.contract", "项目检索投影 sourceValidationMs 无效。")
    elapsed_ms = document.get("elapsedMs")
    if type(elapsed_ms) is not int or elapsed_ms < 0:
        raise _fail("retrieval.contract", "项目检索投影 elapsedMs 无效。")
    facts_projection_version = document.get("factsProjectionVersion")
    if (
        type(facts_projection_version) is not str
        or facts_projection_version not in FACTS_PROJECTION_VERSIONS
    ):
        raise _fail("retrieval.contract", "项目检索投影 factsProjectionVersion 无效。")
    if document.get("qualityGate") is not None:
        raise _fail("retrieval.contract", "项目检索投影不能声称 qualityGate。")
    record_path = document.get("recordPath")
    if type(record_path) is not str or not record_path:
        raise _fail("retrieval.contract", "项目检索投影 recordPath 无效。")
    # searchId already validated as 32-hex above.
    if type(search_id) is str and search_id not in record_path.replace("\\", "/"):
        raise _fail("retrieval.contract", "项目检索投影 recordPath 与 searchId 不一致。")

    detail = document.get("detailRetrieval")
    saved_prefix = PROJECT_RETRIEVAL_VERSION + "-saved-details-"
    has_saved_suffix = type(version) is str and version.startswith(saved_prefix)
    if detail is None:
        if has_saved_suffix:
            raise _fail(
                "retrieval.detail_snapshot",
                "项目检索投影 retrievalVersion 含 saved-details 时必须带 detailRetrieval。",
            )
    else:
        if not has_saved_suffix:
            raise _fail(
                "retrieval.detail_snapshot",
                "项目检索投影带 detailRetrieval 时 retrievalVersion 必须含 saved-details。",
            )
        if type(detail) is not dict:
            raise _fail("retrieval.detail_snapshot", "项目检索 detailRetrieval 必须是对象。")
        suffix = version[len(saved_prefix) :]
        if type(suffix) is not str or not re.fullmatch(r"v[0-9]+", suffix):
            raise _fail("retrieval.detail_snapshot", "项目检索 saved-details 版本后缀无效。")
        manifest_version = detail.get("version")
        if (
            type(manifest_version) is not str
            or manifest_version not in DETAIL_RETRIEVAL_MANIFEST_VERSIONS
        ):
            raise _fail("retrieval.detail_snapshot", "项目检索 detailRetrieval.version 无效。")
        if manifest_version != f"saved-detail-text-{suffix}":
            raise _fail(
                "retrieval.detail_snapshot",
                "项目检索 detailRetrieval.version 与 retrievalVersion 后缀不一致。",
            )
        profile = detail.get("profile")
        if type(profile) is not str or profile not in DETAIL_REFINEMENT_PROFILES:
            raise _fail("retrieval.detail_snapshot", "项目检索 detailRetrieval.profile 无效。")
        for hash_key in ("promptHash", "settingsHash", "snapshotSha256"):
            digest = detail.get(hash_key)
            if type(digest) is not str or not re.fullmatch(r"[0-9a-f]{64}", digest):
                raise _fail(
                    "retrieval.detail_snapshot",
                    f"项目检索 detailRetrieval.{hash_key} 无效。",
                )
        if detail.get("humanLabels") is not None:
            raise _fail(
                "retrieval.detail_snapshot", "项目检索 detailRetrieval 不能声称 humanLabels。"
            )
        if detail.get("qualityGate") is not None:
            raise _fail(
                "retrieval.detail_snapshot", "项目检索 detailRetrieval 不能声称 qualityGate。"
            )
        for count_key in ("totalVisualEvents", "publishedRefinements", "indexedEvents"):
            count = detail.get(count_key)
            if type(count) is not int or count < 0:
                raise _fail(
                    "retrieval.detail_snapshot",
                    f"项目检索 detailRetrieval.{count_key} 无效。",
                )
        detail_sources = detail.get("sources")
        if type(detail_sources) is not list or not detail_sources:
            raise _fail("retrieval.detail_snapshot", "项目检索 detailRetrieval.sources 无效。")
        detail_source_ids: set[str] = set()
        for row in detail_sources:
            if type(row) is not dict:
                raise _fail("retrieval.detail_snapshot", "项目检索 detailRetrieval 源行无效。")
            run_id = row.get("runId")
            if type(run_id) is not str or run_id not in source_ids or run_id in detail_source_ids:
                raise _fail(
                    "retrieval.detail_snapshot",
                    "项目检索 detailRetrieval 源运行不在项目源列表中或重复。",
                )
            detail_source_ids.add(run_id)
            for hash_key in ("sourceSha256", "configHash", "pipelineHash"):
                digest = row.get(hash_key)
                if type(digest) is not str or not re.fullmatch(r"[0-9a-f]{64}", digest):
                    raise _fail(
                        "retrieval.detail_snapshot",
                        f"项目检索 detailRetrieval 源 {hash_key} 无效。",
                    )
            media_id = row.get("mediaId")
            if type(media_id) is not str or not media_id:
                raise _fail(
                    "retrieval.detail_snapshot", "项目检索 detailRetrieval 源 mediaId 无效。"
                )
            pipeline_version = row.get("pipelineVersion")
            if type(pipeline_version) is not str or not pipeline_version:
                raise _fail(
                    "retrieval.detail_snapshot",
                    "项目检索 detailRetrieval 源 pipelineVersion 无效。",
                )
            duration = row.get("durationUs")
            if type(duration) is not int or duration < 0:
                raise _fail(
                    "retrieval.detail_snapshot",
                    "项目检索 detailRetrieval 源 durationUs 无效。",
                )
            project_source = sources_by_run[run_id]
            if any(row.get(key) != project_source.get(key) for key in DETAIL_RETRIEVAL_SOURCE_KEYS):
                raise _fail(
                    "retrieval.detail_snapshot",
                    "项目检索 detailRetrieval 源与项目源身份不一致。",
                )
        if detail_source_ids != source_ids:
            raise _fail(
                "retrieval.detail_snapshot",
                "项目检索 detailRetrieval.sources 必须覆盖全部项目源。",
            )
        refinements = detail.get("refinements")
        if type(refinements) is not list:
            raise _fail(
                "retrieval.detail_snapshot",
                "项目检索 detailRetrieval.refinements 必须是列表。",
            )
        record_attributes: dict[tuple[str, str, str], list[dict[str, object]]] = {}
        indexed_records = 0
        for row in refinements:
            if type(row) is not dict:
                raise _fail("retrieval.detail_snapshot", "项目检索 detailRetrieval 精进行无效。")
            run_id = row.get("runId")
            if type(run_id) is not str or run_id not in source_ids:
                raise _fail(
                    "retrieval.detail_snapshot",
                    "项目检索 detailRetrieval 精进运行不在项目源列表中。",
                )
            event_id = row.get("eventId")
            if type(event_id) is not str or not event_id:
                raise _fail(
                    "retrieval.detail_snapshot",
                    "项目检索 detailRetrieval 精进 eventId 无效。",
                )
            candidate_id = row.get("candidateId")
            if type(candidate_id) is not str or not candidate_id:
                raise _fail(
                    "retrieval.detail_snapshot",
                    "项目检索 detailRetrieval 精进 candidateId 无效。",
                )
            if ":" in event_id and not event_id.startswith(f"{run_id}:"):
                raise _fail(
                    "retrieval.detail_snapshot",
                    "项目检索 detailRetrieval 精进 eventId 不属于源运行。",
                )
            for hash_key in ("requestHash", "payloadHash"):
                digest = row.get(hash_key)
                if type(digest) is not str or not re.fullmatch(r"[0-9a-f]{64}", digest):
                    raise _fail(
                        "retrieval.detail_snapshot",
                        f"项目检索 detailRetrieval 精进 {hash_key} 无效。",
                    )
            attributes = row.get("attributes")
            if type(attributes) is not list:
                raise _fail(
                    "retrieval.detail_snapshot",
                    "项目检索 detailRetrieval 精进 attributes 必须是列表。",
                )
            validated: list[dict[str, object]] = []
            for attribute in attributes:
                if type(attribute) is not dict:
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval 属性行无效。",
                    )
                shot_id = attribute.get("shotId")
                actor_id = attribute.get("actorId")
                part_id = attribute.get("partId")
                if (
                    type(shot_id) is not str
                    or not shot_id
                    or type(part_id) is not str
                    or not part_id
                    or (actor_id is not None and (type(actor_id) is not str or not actor_id))
                ):
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval 属性镜头／主体／部件无效。",
                    )
                for text_key in ("kind", "value", "text"):
                    text = attribute.get(text_key)
                    if type(text) is not str or not text:
                        raise _fail(
                            "retrieval.detail_snapshot",
                            f"项目检索 detailRetrieval 属性 {text_key} 无效。",
                        )
                if attribute.get("status") != "observed":
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval 属性必须来自 observed。",
                    )
                evidence_ids = attribute.get("evidenceIds")
                if type(evidence_ids) is not list or any(
                    type(item) is not str or not item for item in evidence_ids
                ):
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval 属性 evidenceIds 无效。",
                    )
                start_us = attribute.get("startUs")
                end_us = attribute.get("endUs")
                if (
                    type(start_us) is not int
                    or type(end_us) is not int
                    or not 0 <= start_us <= end_us
                ):
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval 属性时间范围无效。",
                    )
                validated.append(attribute)
            record_key = (run_id, event_id, candidate_id)
            if record_key in record_attributes:
                raise _fail(
                    "retrieval.detail_snapshot",
                    "项目检索 detailRetrieval 精进 eventId／candidateId 重复。",
                )
            record_attributes[record_key] = validated
            if validated:
                indexed_records += 1
        total = detail.get("totalVisualEvents")
        published = detail.get("publishedRefinements")
        indexed = detail.get("indexedEvents")
        if (
            type(total) is not int
            or type(published) is not int
            or type(indexed) is not int
            or published != len(refinements)
            or indexed != indexed_records
            or indexed > published
            or published > total
        ):
            raise _fail(
                "retrieval.detail_snapshot",
                "项目检索 detailRetrieval 计数与精进内容不一致。",
            )
        facets = detail.get("semanticFacets")
        facet_count = detail.get("semanticFacetCount")
        if manifest_version == "saved-detail-text-v1":
            if "semanticFacets" in detail or "semanticFacetCount" in detail:
                raise _fail(
                    "retrieval.detail_snapshot",
                    "旧 saved-detail-text-v1 不能声称 semanticFacets。",
                )
        else:
            if type(facets) is not list:
                raise _fail(
                    "retrieval.detail_snapshot",
                    "项目检索 detailRetrieval.semanticFacets 无效。",
                )
            if type(facet_count) is not int or facet_count != len(facets):
                raise _fail(
                    "retrieval.detail_snapshot",
                    "项目检索 detailRetrieval.semanticFacetCount 与 facets 不一致。",
                )
            seen_facet_ids: set[str] = set()
            for facet in facets:
                if type(facet) is not dict:
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval semanticFacet 行无效。",
                    )
                facet_id = facet.get("facetId")
                if (
                    type(facet_id) is not str
                    or not re.fullmatch(r"facet-[a-f0-9]{24}", facet_id)
                    or facet_id in seen_facet_ids
                ):
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval semanticFacet.facetId 无效或重复。",
                    )
                seen_facet_ids.add(facet_id)
                run_id = facet.get("runId")
                if type(run_id) is not str or run_id not in source_ids:
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval semanticFacet 运行不在项目源列表中。",
                    )
                event_id = facet.get("eventId")
                if type(event_id) is not str or not event_id:
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval semanticFacet.eventId 无效。",
                    )
                candidate_id = facet.get("candidateId")
                if type(candidate_id) is not str or not candidate_id:
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval semanticFacet.candidateId 无效。",
                    )
                attributes = record_attributes.get((run_id, event_id, candidate_id))
                if attributes is None:
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval semanticFacet 未对应已保存精进。",
                    )
                shot_id = facet.get("shotId")
                actor_id = facet.get("actorId")
                if (
                    type(shot_id) is not str
                    or not shot_id
                    or (actor_id is not None and (type(actor_id) is not str or not actor_id))
                ):
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval semanticFacet 镜头／主体无效。",
                    )
                expected_facet_id = (
                    "facet-"
                    + hashlib.sha256(
                        json.dumps([candidate_id, shot_id, actor_id]).encode()
                    ).hexdigest()[:24]
                )
                if facet_id != expected_facet_id:
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval semanticFacet.facetId 与身份不一致。",
                    )
                positions = facet.get("attributeIndexes")
                if (
                    type(positions) is not list
                    or not positions
                    or any(type(position) is not int for position in positions)
                ):
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval semanticFacet.attributeIndexes 无效。",
                    )
                first = positions[0]
                if (
                    positions != list(range(first, first + len(positions)))
                    or first < 0
                    or first + len(positions) > len(attributes)
                ):
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval semanticFacet.attributeIndexes 越界。",
                    )
                picked = [attributes[position] for position in positions]
                if any(
                    attribute.get("shotId") != shot_id or attribute.get("actorId") != actor_id
                    for attribute in picked
                ):
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval semanticFacet 属性归属不一致。",
                    )
                facts = facet.get("facts")
                if (
                    type(facts) is not list
                    or not facts
                    or any(type(fact) is not str or not fact for fact in facts)
                ):
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval semanticFacet.facts 无效。",
                    )
                expected_facts = list(dict.fromkeys(str(attribute["text"]) for attribute in picked))
                if facts != expected_facts:
                    raise _fail(
                        "retrieval.detail_snapshot",
                        "项目检索 detailRetrieval semanticFacet.facts 与属性不一致。",
                    )
        snapshot = detail.get("snapshotSha256")
        try:
            canonical = json.dumps(
                {key: value for key, value in detail.items() if key != "snapshotSha256"},
                ensure_ascii=False,
                sort_keys=True,
                allow_nan=False,
            ).encode()
        except (TypeError, ValueError) as exc:
            raise _fail(
                "retrieval.detail_snapshot",
                "项目检索 detailRetrieval 快照无法规范化。",
            ) from exc
        if hashlib.sha256(canonical).hexdigest() != snapshot:
            raise _fail(
                "retrieval.detail_snapshot",
                "项目检索 detailRetrieval 快照与内容不一致。",
            )


def assert_project_search_receipt_contract(
    receipt: object,
    *,
    search_id: str,
    result_bytes: bytes,
) -> None:
    """Refuse project-search receipts that drift from saved result bytes or claim paid work.

    Exact envelope: schemaVersion project-search-receipt-v1, searchId, resultSha256 of the
    on-disk result.json bytes, and inert modelAnalysisCalls/newReservations counters.
    """
    if type(search_id) is not str or not re.fullmatch(r"[a-f0-9]{32}", search_id):
        raise _fail("retrieval.contract", "项目检索 receipt searchId 无效。")
    if type(result_bytes) is not bytes or not result_bytes:
        raise _fail("retrieval.contract", "项目检索 receipt 对照字节无效。")
    expected = {
        "schemaVersion": "project-search-receipt-v1",
        "searchId": search_id,
        "resultSha256": hashlib.sha256(result_bytes).hexdigest(),
        "modelAnalysisCalls": 0,
        "newReservations": 0,
    }
    if receipt != expected:
        raise _fail("retrieval.contract", "项目检索 receipt 与 result 校验失败。")


def refuse_unsearchable_run(run: StoredRun) -> None:
    """Refuse runs that must not back NL search or formal acceptance queries."""
    if run.status == RunStatus.FAILED and run.error_code == "analysis.coverage_gap":
        raise _fail(
            "retrieval.coverage_gap",
            "该分析保留覆盖缺口，未获完整资格，不能用于检索或正式验收。",
        )
    if run.status != RunStatus.COMPLETED:
        raise _fail(
            "storage.run_incomplete",
            "只能检索已完成并校验的分析记录。",
        )


async def load_searchable_timeline(store: TimelineStore, run_id: str) -> StoredTimeline:
    """Load one Completed timeline for search, with coverage-gap-specific refusal."""
    # Prefer run metadata before the heavy timeline load when the store exposes it.
    # Test doubles may only implement load_completed_timeline; still gate on timeline.run.
    load_run = getattr(store, "load_run", None)
    if callable(load_run):
        refuse_unsearchable_run(await load_run(run_id))
    timeline = await store.load_completed_timeline(run_id)
    refuse_unsearchable_run(timeline.run)
    return timeline


def _tokens(text: str) -> tuple[str, ...]:
    text = unicodedata.normalize("NFKC", text).casefold()
    for filler in _CHINESE_FILLER:
        text = text.replace(filler, " ")
    tokens = []
    for word in re.findall(r"[a-z0-9]+|[\u3400-\u9fff]+", text):
        if word.isascii():
            if word not in _STOP_WORDS:
                tokens.append(word)
        elif len(word) == 1:
            tokens.append(word)
        else:
            tokens.extend(word[index : index + 2] for index in range(len(word) - 1))
    return tuple(tokens)


def _overlap(left: SourceRange, right: SourceRange) -> int:
    return max(0, min(left.end_us, right.end_us) - max(left.start_us, right.start_us))


def _evidence_overlaps(evidence: EvidenceReference, interval: SourceRange) -> bool:
    clock = evidence.source_time
    return (
        interval.start_us <= clock.time_us < interval.end_us
        if isinstance(clock, SourceInstant)
        else _overlap(clock, interval) > 0
    )


def _interval_matches(
    left: Sequence[SourceInstant | SourceRange], right: Sequence[SourceInstant | SourceRange]
) -> dict[int, list[int]]:
    """Report intersecting pairs, keeping the original right-side order."""
    if not left or not right:
        return {}
    edges: list[tuple[int, bool, int, int]] = []
    for side, intervals in enumerate((left, right)):
        for index, interval in enumerate(intervals):
            if isinstance(interval, SourceInstant):
                start, end = interval.time_us, interval.time_us + 1
            else:
                start, end = interval.start_us, interval.end_us
            edges.append((start, True, side, index))
            edges.append((end, False, side, index))
    # End before start at a shared boundary: source intervals are half-open.
    active: tuple[set[int], set[int]] = (set(), set())
    matches: dict[int, list[int]] = {}
    for _, opening, side, index in sorted(edges):
        if not opening:
            active[side].remove(index)
            continue
        for other in active[1 - side]:
            i, j = (other, index) if side else (index, other)
            matches.setdefault(i, []).append(j)
        active[side].add(index)
    for indices in matches.values():
        indices.sort()
    return matches


def _documents(timeline: StoredTimeline, *, namespace: bool = False) -> tuple[_Document, ...]:
    run, asset = timeline.run, timeline.run.asset
    refuse_unsearchable_run(run)
    prefix = f"{run.run_id}:" if namespace else ""
    evidence = {item.evidence_id: item for item in timeline.evidence}
    if len(evidence) != len(timeline.evidence):
        raise _fail("retrieval.timeline_invalid", "时间轴证据标识重复。")
    for item in timeline.evidence:
        if (
            item.media_id != asset.media_id
            or item.source_time.duration_us != asset.duration_us
            or not item.evidence_id.startswith(f"{run.run_id}:")
        ):
            raise _fail("retrieval.timeline_invalid", "时间轴证据关联不一致。")
    for segment in timeline.transcripts:
        if (
            segment.media_id != asset.media_id
            or segment.source_range.duration_us != asset.duration_us
        ):
            raise _fail("retrieval.timeline_invalid", "转录与源媒体关联不一致。")
    speech = [segment.source_range for segment in timeline.transcripts]
    matches = _interval_matches([event.source_range for event in timeline.events], speech)
    covered: set[int] = set()
    documents = []
    seen = set()
    for event_index, event in enumerate(timeline.events):
        if (
            event.run_id != run.run_id
            or event.media_id != asset.media_id
            or event.source_range.duration_us != asset.duration_us
            or event.event_id in seen
            or not event.evidence_ids
            or any(
                identifier not in evidence
                or not _evidence_overlaps(evidence[identifier], event.source_range)
                for identifier in event.evidence_ids
            )
        ):
            raise _fail("retrieval.timeline_invalid", "事件区间、标识或证据关联无效。")
        seen.add(event.event_id)
        indices = matches.pop(event_index, [])
        transcripts = tuple(timeline.transcripts[i].text for i in indices)
        # Suppress an independent speech hit only if one event covers at least half.
        for i in indices:
            if 2 * _overlap(speech[i], event.source_range) >= speech[i].end_us - speech[i].start_us:
                covered.add(i)
        positive_parts = (*display_facts(event.observable_facts), *transcripts)
        positive_text = "\n".join(positive_parts).strip()
        text = "\n".join((*positive_parts, *event.mechanic_tags)).strip()
        if text:
            documents.append(
                _Document(
                    f"{prefix}event:{event.event_id}",
                    event.event_id,
                    asset.media_id,
                    event.source_range,
                    tuple(sorted(set(event.evidence_ids))),
                    event.observable_facts,
                    event.mechanic_tags,
                    text,
                    run.run_id,
                    f"event:{event.event_id}",
                    positive_text=positive_text,
                )
            )
    documents.extend(_standalone_speech(timeline, covered, prefix))
    return tuple(sorted(documents, key=lambda item: (item.source_range.start_us, item.identifier)))


def _standalone_speech(timeline: StoredTimeline, covered: set[int], prefix: str) -> list[_Document]:
    run, asset = timeline.run, timeline.run.asset
    documents = []
    standalone = [
        segment
        for index, segment in enumerate(timeline.transcripts)
        if index not in covered and segment.text.strip()
    ]
    audio = [item for item in timeline.evidence if item.kind == "audio"] if standalone else []
    links = _interval_matches(
        [segment.source_range for segment in standalone], [item.source_time for item in audio]
    )
    for index, segment in enumerate(standalone):
        references = tuple(sorted(audio[i].evidence_id for i in links.get(index, ())))
        if not references:
            continue
        text_hash = hashlib.sha256(segment.text.encode("utf-8")).hexdigest()
        identity = (
            f"transcript:{segment.source_range.start_us}:{segment.source_range.end_us}:{text_hash}"
        )
        documents.append(
            _Document(
                prefix + identity,
                None,
                asset.media_id,
                segment.source_range,
                references,
                (segment.text,),
                (),
                segment.text,
                run.run_id,
                identity,
                positive_text=segment.text,
            )
        )
    return documents


def candidate_sources(timeline: StoredTimeline) -> tuple[CandidateSource, ...]:
    """Project original candidate identities without scores, embeddings or another search.

    Inventory is derived from the same searchable documents as ``search_timeline``:
    coverage-gap / unsearchable runs refuse here too. Facts are observable facts only
    (mechanicTags never appear as a substitute). Ordering follows document time order.
    Candidate ids are stable and must align with search hit identities for the same run.
    """
    sources = tuple(
        CandidateSource(
            item.candidate_id,
            item.event_id,
            item.media_id,
            item.source_range,
            item.evidence_ids,
            item.facts,
        )
        for item in _documents(timeline)
    )
    assert_candidate_sources_contract(sources)
    return sources


def _lexical_query(query: str) -> str:
    folded = unicodedata.normalize("NFKC", query).casefold().replace("’", "'")
    extras: list[str] = []
    for word, term in _CROSS_LINGUAL_TERMS:
        if re.search(rf"(?<![a-z0-9_]){re.escape(word)}(?![a-z0-9_])", folded):
            extras.append(term)
    # Reuse only the known Chinese action aliases. Expanding English words such
    # as "jump" would also match game titles like JUMP ASSEMBLE. Negative-intent
    # queries retain their previous behavior, without new absence semantics.
    if not _NEGATIVE_QUERY_INTENT.search(folded):
        for match in _ACTION_MENTION.finditer(folded):
            extras.extend(
                term for term in _ACTION_TERMS[_ACTION_BY_TERM[match.group()]] if not term.isascii()
            )
    if not extras:
        return query
    return query + "\n" + " ".join(dict.fromkeys(extras))


def _denied_action_documents(documents: tuple[_Document, ...], query: str) -> frozenset[str]:
    """Reject only recognized query actions mentioned exclusively in explicit denials.

    Unknown wording stays eligible. Any unnegated occurrence in observable facts or
    transcripts, including a separate affirmative clause, defeats exclusion. Bare
    mechanicTags alone do not defeat an exclusive fact denial (TD010). Absence
    queries retain existing ranking; this guard does not implement negative-query
    semantics.
    """
    folded_query = unicodedata.normalize("NFKC", query).casefold().replace("’", "'")
    if _NEGATIVE_QUERY_INTENT.search(folded_query):
        return frozenset()
    actions = {_ACTION_BY_TERM[match.group()] for match in _ACTION_MENTION.finditer(folded_query)}
    if not actions:
        return frozenset()
    denied = set()
    for document in documents:
        # Facts/transcripts only — never fall back to tag-bearing text (TD010).
        # Title brands like JUMP ASSEMBLE are not gameplay jump affirmations (TD004).
        source = _neutralize_title_brands(document.positive_text)
        text = unicodedata.normalize("NFKC", source).casefold().replace("’", "'")
        spans = tuple(
            match.span()
            for match in _EXPLICIT_DENIAL.finditer(text)
            if not _UNCERTAIN_DENIAL_PREFIX.search(text[max(0, match.start() - 32) : match.start()])
        )
        negative_actions, other_actions = set(), set()
        for match in _ACTION_MENTION.finditer(text):
            action = _ACTION_BY_TERM[match.group()]
            if action not in actions:
                continue
            if any(start <= match.start() and match.end() <= end for start, end in spans):
                negative_actions.add(action)
            else:
                other_actions.add(action)
        if negative_actions and not other_actions:
            denied.add(document.identifier)
    return frozenset(denied)


@lru_cache(maxsize=1)
def _corpus_tokens(texts: tuple[str, ...]) -> tuple[tuple[str, ...], ...]:
    return tuple(_tokens(_neutralize_title_brands(text)) for text in texts)


def _lexical_scores(documents: tuple[_Document, ...], query: str) -> dict[str, float]:
    terms = frozenset(_tokens(_lexical_query(query)))
    if not terms or not documents:
        return {}
    total_length = 0
    matches = []
    document_frequency: Counter[str] = Counter()
    texts = tuple(document.text for document in documents)
    rows = _corpus_tokens(texts) if sum(map(len, texts)) <= 1_000_000 else None
    for index, document in enumerate(documents):
        tokens = (
            rows[index] if rows is not None else _tokens(_neutralize_title_brands(document.text))
        )
        total_length += len(tokens)
        if terms.isdisjoint(tokens):
            continue
        counter = Counter(token for token in tokens if token in terms)
        document_frequency.update(counter.keys())
        matches.append((document.identifier, len(tokens), counter))
    average = total_length / len(documents)
    scores = {}
    for identifier, length, counter in matches:
        score = 0.0
        for term in terms:
            frequency = counter[term]
            if frequency:
                idf = math.log(
                    1
                    + (len(documents) - document_frequency[term] + 0.5)
                    / (document_frequency[term] + 0.5)
                )
                score += (
                    idf * frequency * 2.2 / (frequency + 1.2 * (0.25 + 0.75 * length / average))
                )
        if score > 0:
            scores[identifier] = score
    return scores


def _cosine(left: Embedding, right: Embedding) -> float:
    left_norm = math.hypot(*left.vector)
    right_norm = math.hypot(*right.vector)
    if (
        not left_norm
        or not right_norm
        or not math.isfinite(left_norm)
        or not math.isfinite(right_norm)
    ):
        raise _fail("retrieval.embedding_invalid", "检索向量不能为空。")
    return max(
        -1.0,
        min(
            1.0,
            math.fsum(
                (a / left_norm) * (b / right_norm)
                for a, b in zip(left.vector, right.vector, strict=True)
            ),
        ),
    )


def _cosine_scores(query: Embedding, passages: Sequence[Embedding]) -> list[float]:
    """Reuse the query norm while preserving scalar divide, multiply and fsum order."""
    norm = math.hypot(*query.vector)
    if not norm or not math.isfinite(norm):
        raise _fail("retrieval.embedding_invalid", "检索向量不能为空。")
    unit = tuple(value / norm for value in query.vector)
    if len(passages) > 8192 and len(unit) == 384:
        return _long_cosines(unit, passages)
    scores = []
    for passage in passages:
        length = math.hypot(*passage.vector)
        if not length or not math.isfinite(length) or len(passage.vector) != len(unit):
            raise _fail("retrieval.embedding_invalid", "检索向量为空或维度不一致。")
        normalized = map(truediv, passage.vector, repeat(length))
        score = math.fsum(map(mul, unit, normalized))
        scores.append(max(-1.0, min(1.0, score)))
    return scores


def _long_cosines(unit: tuple[float, ...], passages: Sequence[Embedding]) -> list[float]:
    # E5's retrieval extra includes NumPy. Only batch the elementwise operations:
    # matrix dot products change reduction order and can invert near ties.
    try:
        import numpy as np
    except ImportError as error:
        raise AppError(
            "retrieval.embedding_missing",
            "长时间轴语义检索需要本机检索组件 NumPy。",
            ExitCode.ENVIRONMENT,
        ) from error

    scores: list[float] = []
    query = np.asarray(unit, dtype=np.float64)
    pack = struct.Struct(f"{len(unit)}d").pack
    for start in range(0, len(passages), 256):
        rows = [item.vector for item in passages[start : start + 256]]
        lengths = [math.hypot(*row) for row in rows]
        if any(len(row) != len(unit) for row in rows) or not all(
            value and math.isfinite(value) for value in lengths
        ):
            raise _fail("retrieval.embedding_invalid", "检索向量为空或维度不一致。")
        if isinstance(rows[0], tuple):
            # Pack native doubles without NumPy's per-element tuple conversion.
            block = bytearray().join(pack(*row) for row in rows)
            values = np.frombuffer(block, dtype=np.float64).reshape(len(rows), len(unit))
        else:
            # Studio already retains packed rows: copy directly from their buffers.
            values = np.array(rows, dtype=np.float64)
        values /= np.asarray(lengths)[:, None]
        values *= query
        scores.extend(max(-1.0, min(1.0, math.fsum(row.tolist()))) for row in values)
    return scores


def _duplicate(left: _Document, right: _Document) -> bool:
    if left.media_id != right.media_id:
        return False
    intersection = _overlap(left.source_range, right.source_range)
    minimum = min(
        left.source_range.end_us - left.source_range.start_us,
        right.source_range.end_us - right.source_range.start_us,
    )
    if left.identifier == right.identifier:
        return True
    if not intersection or intersection / minimum < 0.5:
        return False
    left_terms, right_terms = (
        set(_tokens(" ".join(display_facts(left.facts)))),
        set(_tokens(" ".join(display_facts(right.facts)))),
    )
    union = left_terms | right_terms
    similarity = len(left_terms & right_terms) / len(union) if union else 0
    return (
        similarity >= 0.6
        or bool(set(left.evidence_ids) & set(right.evidence_ids))
        and similarity >= 0.35
    )


async def search_timeline(
    timeline: StoredTimeline,
    query: str,
    *,
    top_k: int = 10,
    mode: RetrievalMode = "hybrid",
    embedding_provider: EmbeddingProvider | None = None,
    context: CancellationContext | None = None,
    min_similarity: float = 0.80,
    min_semantic_margin: float = 0.02,
) -> SearchResult:
    return await _search_documents(
        timeline.run.run_id,
        (timeline,),
        query,
        top_k=top_k,
        mode=mode,
        embedding_provider=embedding_provider,
        context=context,
        min_similarity=min_similarity,
        min_semantic_margin=min_semantic_margin,
    )


async def search_timelines(
    timelines: tuple[StoredTimeline, ...],
    query: str,
    *,
    top_k: int = 10,
    mode: RetrievalMode = "hybrid",
    embedding_provider: EmbeddingProvider | None = None,
    context: CancellationContext | None = None,
    min_similarity: float = 0.80,
    min_semantic_margin: float = 0.02,
    supplement: RetrievalSupplement | None = None,
) -> ProjectSearchResult:
    """Rank one joint corpus, retaining each original task/candidate identity."""
    if not 1 <= len(timelines) <= 100:
        raise _fail("retrieval.scope", "请选择1–100个已完成任务。")
    timelines = tuple(sorted(timelines, key=lambda item: item.run.run_id))
    sources = tuple(item.run for item in timelines)
    if (
        len({run.run_id for run in sources}) != len(sources)
        or len({run.asset.media_id for run in sources}) != len(sources)
        or len({run.asset.sha256 for run in sources}) != len(sources)
    ):
        raise _fail("retrieval.scope", "任务不能重复，同一原录像请只选择一个分析版本。")
    identity = json.dumps(
        [
            (
                run.run_id,
                run.config_hash,
                run.configuration.pipeline_hash,
                run.asset.media_id,
                run.asset.sha256,
                run.asset.duration_us,
            )
            for run in sources
        ],
        ensure_ascii=False,
        separators=(",", ":"),
    )
    if supplement is not None:
        if (
            not re.fullmatch(r"[a-f0-9]{64}", supplement.snapshot_sha256)
            or supplement.projection_version
            not in {"saved-detail-text-v1", "saved-detail-text-v2", "saved-detail-text-v3"}
            or supplement.projection_version == "saved-detail-text-v1"
            and supplement.semantic_facets
        ):
            raise _fail("retrieval.supplement", "已有细节的语料快照无效。")
        identity += "\n" + supplement.projection_version + ":" + supplement.snapshot_sha256
    scope_id = "project-" + hashlib.sha256(identity.encode("utf-8")).hexdigest()[:32]
    result = await _search_documents(
        scope_id,
        timelines,
        query,
        namespace=True,
        top_k=top_k,
        mode=mode,
        embedding_provider=embedding_provider,
        context=context,
        min_similarity=min_similarity,
        min_semantic_margin=min_semantic_margin,
        supplement=supplement,
    )
    # Scope validation enforces one run per media ID, including transcript-only hits.
    owners = {run.asset.media_id: run.run_id for run in sources}
    project = ProjectSearchResult(
        scope_id,
        result.query,
        result.mode,
        sources,
        tuple(ProjectCandidateClip(owners[item.media_id], item) for item in result.candidates),
        result.embedding_metadata,
        result.min_similarity,
        result.min_semantic_margin,
        result.abstention_reason,
        PROJECT_RETRIEVAL_VERSION
        + (
            "-saved-details-" + supplement.projection_version.rsplit("-", 1)[1]
            if supplement
            else ""
        ),
        result.semantic_detail_matches,
        result.lexical_detail_matches,
        result.score_is_probability,
    )
    assert_project_search_result_contract(project)
    return project


@lru_cache(maxsize=1)
def _project_documents(timelines: tuple[StoredTimeline, ...]) -> tuple[_Document, ...]:
    # Compare the complete immutable timelines, including evidence and source clocks.
    return tuple(row for timeline in timelines for row in _documents(timeline, namespace=True))


async def _search_documents(
    run_id: str,
    timelines: tuple[StoredTimeline, ...],
    query: str,
    *,
    namespace: bool = False,
    top_k: int = 10,
    mode: RetrievalMode = "hybrid",
    embedding_provider: EmbeddingProvider | None = None,
    context: CancellationContext | None = None,
    min_similarity: float = 0.80,
    min_semantic_margin: float = 0.02,
    supplement: RetrievalSupplement | None = None,
) -> SearchResult:
    """Rank validated source intervals; scores are ranking signals, never probabilities.

    The semantic cutoff is a tunable uncalibrated demo parameter, not a quality gate.
    Callers must obtain the timeline through load_searchable_timeline (or an equivalent Completed gate) to check file integrity.
    """
    if (
        type(top_k) is not int
        or not 1 <= top_k <= 100
        or mode not in ("lexical", "semantic", "hybrid")
    ):
        raise _fail("retrieval.configuration", "检索模式或结果数量无效。")
    if (
        type(min_similarity) not in (int, float)
        or not math.isfinite(min_similarity)
        or not -1 <= min_similarity <= 1
    ):
        raise _fail("retrieval.configuration", "语义检索阈值无效。")
    if (
        type(min_semantic_margin) not in (int, float)
        or not math.isfinite(min_semantic_margin)
        or not 0 <= min_semantic_margin <= 2
    ):
        raise _fail("retrieval.configuration", "语义检索分差阈值无效。")
    if not isinstance(query, str) or len(query) > 4096:
        raise _fail("retrieval.query", "查询须为不超过4096字符的文本。")
    if namespace and sum(len(t.events) + len(t.transcripts) for t in timelines) <= 25_000:
        documents = _project_documents(timelines)
    else:
        documents = tuple(
            row for timeline in timelines for row in _documents(timeline, namespace=namespace)
        )
    facets: tuple[SemanticFacet, ...] = supplement.semantic_facets if supplement else ()
    grouped = supplement is not None and supplement.projection_version == "saved-detail-text-v3"
    if supplement is not None:
        extra = {row.candidate_id: row.facts for row in supplement.candidates}
        visual = {row.candidate_id for row in documents if row.event_id is not None}
        if (
            len(extra) != len(supplement.candidates)
            or not set(extra) <= visual
            or any(
                type(facts) is not tuple
                or not 1 <= len(facts) <= 256
                or any(type(fact) is not str or not fact or len(fact) > 4096 for fact in facts)
                for facts in extra.values()
            )
        ):
            raise _fail("retrieval.supplement", "细节文字与原视觉候选不一致。")
        if (
            len(facets) > 20_000
            or len({row.facet_id for row in facets}) != len(facets)
            or any(
                type(row.facet_id) is not str
                or not re.fullmatch(r"facet-[a-f0-9]{24}", row.facet_id)
                or row.candidate_id not in extra
                or type(row.facts) is not tuple
                or not row.facts
                or any(
                    type(fact) is not str or fact not in extra[row.candidate_id]
                    for fact in row.facts
                )
                or len("\n".join(row.facts)) > 8192 - len("passage: ")
                for row in facets
            )
        ):
            raise _fail("retrieval.supplement", "人物细节组与原候选不一致或超过20,000组。")
        documents = tuple(
            replace(
                row,
                text=row.text if grouped else row.text + "\n" + "\n".join(extra[row.candidate_id]),
                supplemental_facts=extra[row.candidate_id],
            )
            if row.candidate_id in extra
            else row
            for row in documents
        )
    query = query.strip()
    if context is not None:
        if context.run_id != run_id:
            raise _fail("retrieval.configuration", "检索上下文关联无效。")
        context.check_cancelled()
    if not _tokens(query):
        empty = SearchResult(
            run_id,
            query,
            mode,
            (),
            min_similarity=min_similarity,
            min_semantic_margin=min_semantic_margin,
            abstention_reason="empty_query",
        )
        assert_search_result_contract(empty)
        return empty
    if not documents:
        bare = SearchResult(
            run_id,
            query,
            mode,
            (),
            min_similarity=min_similarity,
            min_semantic_margin=min_semantic_margin,
            abstention_reason="no_searchable_documents",
        )
        assert_search_result_contract(bare)
        return bare
    denied_actions = (
        _denied_action_documents(documents, query)
        | _title_brand_action_noise_documents(documents, query)
        | _tag_only_action_noise_documents(documents, query)
        | _negative_query_weak_overlap_documents(documents, query)
        | _shoot_proxy_noise_documents(documents, query)
        | _automotive_repair_mismatch_documents(documents, query)
        | _boss_partial_match_noise_documents(documents, query)
        | _armor_evidence_mismatch_documents(documents, query)
        | _shockwave_evidence_mismatch_documents(documents, query)
        | _brawl_mode_title_noise_documents(documents, query)
        | _cutscene_tag_only_noise_documents(documents, query)
    )
    lexical_winners: dict[str, str] = {}
    lexical_documents = documents
    facet_documents: tuple[_Document, ...] = ()
    if grouped and mode != "semantic":
        by_candidate = {row.candidate_id: row for row in documents}
        facet_documents = tuple(
            replace(
                by_candidate[facet.candidate_id],
                identifier=facet.facet_id,
                text="\n".join(facet.facts),
            )
            for facet in facets
        )
        lexical_documents += facet_documents
    lexical = (
        {
            identifier: score
            for identifier, score in _lexical_scores(lexical_documents, query).items()
            if identifier not in denied_actions
        }
        if mode != "semantic"
        else {}
    )
    if facet_documents:
        identifiers = {row.candidate_id: row.identifier for row in documents}
        for lexical_facet in facet_documents:
            score = lexical.pop(lexical_facet.identifier, None)
            identifier = identifiers[lexical_facet.candidate_id]
            if (
                score is not None
                and identifier not in denied_actions
                and score > lexical.get(identifier, -1.0)
            ):
                lexical[identifier] = score
                lexical_winners[identifier] = lexical_facet.identifier
    semantic = {}
    facet_winners: dict[str, str] = {}
    metadata = None
    abstention_reason = None
    event_embeddings: tuple[Embedding, ...] = ()
    if mode != "lexical":
        if embedding_provider is None:
            raise AppError(
                "retrieval.embedding_missing",
                "语义检索需要已准备的本地模型；可显式使用lexical模式。",
                ExitCode.ENVIRONMENT,
            )
        texts = (
            f"query: {query}",
            *(f"passage: {item.text}" for item in documents),
            *("passage: " + "\n".join(item.facts) for item in facets),
        )
        embedding_result = await embedding_provider.embed(
            EmbeddingRequest(run_id, texts, "embedding-v1"),
            context or CancellationContext(run_id, 120),
        )
        if context is not None:
            context.check_cancelled()
        if embedding_result.status != ProviderStatus.COMPLETED or embedding_result.output is None:
            raise AppError(
                embedding_result.error.code
                if embedding_result.error is not None
                else "retrieval.embedding_failed",
                "本地语义模型未完成检索向量计算。",
                ExitCode.CANCELLED
                if embedding_result.status == ProviderStatus.CANCELLED
                else ExitCode.PROVIDER,
            )
        embeddings = embedding_result.output
        if len(embeddings) != len(texts) or any(
            embedding.space != embeddings[0].space
            or embedding.text_hash != hashlib.sha256(text.encode("utf-8")).hexdigest()
            or embedding.subject_id != f"{run_id}:{index}"
            for index, (embedding, text) in enumerate(zip(embeddings, texts, strict=True))
        ):
            raise _fail("retrieval.embedding_invalid", "模型返回的向量空间、数量或文本关联不一致。")
        metadata = embedding_result.metadata
        document_embeddings = embeddings[1 : 1 + len(documents)]
        # Only single-run searches persist event embeddings.
        if not namespace:
            event_embeddings = tuple(
                replace(embedding, subject_id=document.event_id)
                for document, embedding in zip(documents, document_embeddings, strict=True)
                if document.event_id is not None
            )
        cosine_scores = _cosine_scores(embeddings[0], embeddings[1:])
        similarities = {
            document.identifier: score
            for document, score in zip(documents, cosine_scores[: len(documents)], strict=True)
        }
        identifiers = {row.candidate_id: row.identifier for row in documents} if facets else {}
        for facet, similarity in zip(facets, cosine_scores[len(documents) :], strict=True):
            identifier = identifiers[facet.candidate_id]
            if similarity > similarities[identifier]:
                similarities[identifier] = similarity
                facet_winners[identifier] = facet.facet_id
        for document in documents:
            similarity = similarities[document.identifier]
            if similarity >= min_similarity and document.identifier not in denied_actions:
                semantic[document.identifier] = similarity
        # TD004: semantic channel for action queries needs positive-text action evidence.
        # Stops EqualSimilarity / high-cosine tails from reviving held-gun or unrelated clips.
        # Tags count only for actions whose tags are not liberally painted (attack, TD010/TD024).
        action_names = _query_actions(query)
        if action_names and not _NEGATIVE_QUERY_INTENT.search(
            unicodedata.normalize("NFKC", query).casefold().replace("’", "'")
        ):
            allowed = {
                document.identifier
                for document in documents
                if action_names
                & (
                    _positive_actions(document.positive_text)
                    | (_positive_actions("\n".join(document.tags)) - _TAG_ONLY_NOISE_ACTIONS)
                )
            }
            semantic = {
                identifier: score for identifier, score in semantic.items() if identifier in allowed
            }
        if mode == "hybrid" and semantic:
            # An uncalibrated candidate truncation window limits E5's high-cosine tail.
            # Repeated independent occurrences with equal scores remain eligible.
            best_similarity = max(semantic.values())
            semantic = {
                identifier: similarity
                for identifier, similarity in semantic.items()
                if similarity >= best_similarity - min_semantic_margin
            }
        if mode == "hybrid" and not lexical and semantic:
            # E5 absolute cosines are high even for unrelated text. Contrast distinct
            # descriptions, grouping repeated independent occurrences for this check.
            groups: dict[str, float] = {}
            for document in documents:
                if document.identifier in denied_actions:
                    continue
                description = (
                    unicodedata.normalize(
                        "NFKC", "\n".join(document.facts + document.supplemental_facts)
                    )
                    .casefold()
                    .strip()
                )
                groups[description] = max(
                    groups.get(description, -1.0), similarities[document.identifier]
                )
            ordered = sorted(groups.values(), reverse=True)
            if (
                len(ordered) > 1
                and ordered[0] - ordered[1] < min_semantic_margin
                or len(ordered) == 1
                and ordered[0] < 0.90
            ):
                semantic = {}
                abstention_reason = "semantic_ambiguity_without_lexical_anchor"
    if mode == "lexical":
        scores, score_kind = lexical, "bm25"
    elif mode == "semantic":
        scores, score_kind = semantic, "cosine"
    else:
        scores = {}
        for component in (lexical, semantic):
            for rank, (identifier, _) in enumerate(
                sorted(component.items(), key=lambda pair: (-pair[1], pair[0])), 1
            ):
                scores[identifier] = scores.get(identifier, 0.0) + 1 / (60 + rank)
        score_kind = "rrf-bm25-cosine"
    selected: list[_Document] = []
    candidates = []
    for document in sorted(
        documents,
        key=lambda item: (
            -scores.get(item.identifier, -1),
            item.source_range.start_us,
            item.identifier,
        ),
    ):
        if document.identifier not in scores or any(
            _duplicate(document, item) for item in selected
        ):
            continue
        selected.append(document)
        signals = []
        if document.identifier in lexical:
            signals.append(f"BM25={lexical[document.identifier]:.4f}")
            if document.identifier in lexical_winners:
                signals.append(f"lexicalDetailFacet={lexical_winners[document.identifier]}")
        if document.identifier in semantic:
            signals.append(f"cosine={semantic[document.identifier]:.4f}")
            if document.identifier in facet_winners:
                signals.append(f"detailFacet={facet_winners[document.identifier]}")
        evidence_channel = _action_lexical_evidence(document, query)
        if evidence_channel is not None:
            signals.append(f"lexicalEvidence={evidence_channel}")
        candidates.append(
            CandidateClip(
                document.candidate_id,
                document.event_id,
                document.media_id,
                document.source_range,
                scores[document.identifier],
                score_kind,
                document.evidence_ids,
                document.facts,
                "; ".join(signals) + "; ranking signal, not probability",
                evidence_channel,
            )
        )
        if len(candidates) == top_k:
            break
    if not candidates and abstention_reason is None:
        folded_query = unicodedata.normalize("NFKC", query).casefold().replace("’", "'")
        if not _NEGATIVE_QUERY_INTENT.search(folded_query):
            actions = {
                _ACTION_BY_TERM[match.group()] for match in _ACTION_MENTION.finditer(folded_query)
            }
            if actions:
                # Action query produced no survivors after denial / title-brand /
                # tag-only noise filters (or corpus lacks positive evidence).
                abstention_reason = "no_positive_action_evidence"
    result = SearchResult(
        run_id,
        query,
        mode,
        tuple(candidates),
        metadata,
        min_similarity=min_similarity,
        min_semantic_margin=min_semantic_margin,
        abstention_reason=abstention_reason,
        event_embeddings=event_embeddings,
        semantic_detail_matches=tuple(
            (row.candidate_id, facet_winners[row.identifier])
            for row in selected
            if row.identifier in semantic and row.identifier in facet_winners
        ),
        lexical_detail_matches=tuple(
            (row.candidate_id, lexical_winners[row.identifier])
            for row in selected
            if row.identifier in lexical_winners
        ),
    )
    assert_search_result_contract(result)
    return result
