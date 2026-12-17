"""Select bounded gameplay highlights from saved observations and neighboring footage."""

import re
from collections.abc import Sequence
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any

from gamingcreator.application.creation_modes import StructureAllocation
from gamingcreator.application.observation_assertions import clauses, denied
from gamingcreator.application.showcase_topics import asserted_clause, retained_source_uses
from gamingcreator.domain.creation import CreativeBrief
from gamingcreator.domain.time import SourceRange, source_time_within

if TYPE_CHECKING:
    from gamingcreator.application.creation_modes import Score
    from gamingcreator.application.creative_planner import CreationClip

_RULES = tuple(
    (label, re.compile(fact, re.I), re.compile(tag, re.I))
    for label, fact, tag in (
        ("反杀", r"反杀", r"反杀|counter.?kill"),
        ("连杀", r"连杀|双杀|三杀|四杀|五杀", r"连杀|双杀|三杀|四杀|五杀|multi.?kill"),
        ("击杀", r"击杀|击毙", r"击杀|kill"),
        ("稀有掉落", r"稀有掉落|掉落.{0,8}(?:稀有|传说|史诗)", r"稀有掉落|rare.?drop"),
        ("极限操作", r"极限(?:闪避|操作|反应)|丝血存活", r"极限操作|极限闪避"),
        ("Boss 攻击", r"(?<![a-z])boss.{0,12}(?:攻击|挥|扑|释放)", r"boss\s*攻击"),
        (
            "击倒",
            r"击倒|(?:击中|命中|攻击).{0,14}(?:后仰|随后|向侧方)?倒地",
            r"击倒|敌人倒地|knockdown",
        ),
        ("主播反应", r"(?:主播|玩家).{0,8}(?:大笑|欢呼|惊呼|尖叫)", r"主播反应|主播欢呼"),
        ("搞笑事件", r"搞笑事件|意外.{0,12}(?:引发笑声|惹得主播大笑)", r"搞笑事件"),
    )
)
_AMBIGUOUS = re.compile(r"未|无法|不确定|不曾|并非|不是|可能|疑似|似乎|没有|没被|或")
_CUT = re.compile(r"(?:画面|场景|镜头)(?:又|随后)?切换|转场|过场动画")
_MAX_GAP_US = 600_000
_CONTEXT_SECONDS = 2


@dataclass(frozen=True, slots=True)
class Highlight:
    label: str
    kind: str
    quote: str
    priority: int


@dataclass(slots=True)
class HighlightCut:
    allocation: StructureAllocation
    hints: dict[tuple[str, str], Highlight]


def _affirmed(fact: str, pattern: re.Pattern[str]) -> bool:
    return any(
        not denied(clause, *hit.span())
        for clause in clauses(fact)
        if not _AMBIGUOUS.search(clause)
        for hit in pattern.finditer(clause)
    )


def retained_highlight_topics(row: dict[str, Any]) -> list[str]:
    """Recheck saved quotes, not their generated labels or the editable script."""
    topics = []
    for use in retained_source_uses(row):
        quote = use.get("observationQuote")
        if not isinstance(quote, str):
            continue
        for label, fact, tag in _RULES:
            if label != use.get("topic"):
                continue
            if (use.get("evidenceKind") == "fact" and _affirmed(quote, fact)) or (
                use.get("evidenceKind") == "tag" and tag.fullmatch(quote.strip())
            ):
                topics.append(label)
    return topics


def _matches(clip: "CreationClip") -> Highlight | None:
    event = clip.event
    for priority, (label, fact_pattern, tag_pattern) in enumerate(_RULES):
        if event.modality == "audio" and label not in ("主播反应", "搞笑事件"):
            continue
        if fact_pattern.search(event.uncertainty or ""):
            continue
        for fact in event.observable_facts:
            if _affirmed(fact, fact_pattern):
                return Highlight(label, "fact", fact, priority)
        # If this kind was mentioned but never affirmed, its fallback tag is
        # not independent evidence. Other kinds and positive clauses still qualify.
        if any(fact_pattern.search(fact) for fact in event.observable_facts):
            continue
        tag = next((tag for tag in event.mechanic_tags if tag_pattern.fullmatch(tag.strip())), "")
        if tag:
            return Highlight(label, "tag", tag, priority)
    return None


def _frames(clip: "CreationClip", fps: int) -> int:
    return (clip.framing.end_us - clip.framing.start_us) * fps // 1_000_000


def _overlaps(candidate: "CreationClip", chosen: Sequence["CreationClip"]) -> bool:
    range_ = candidate.framing
    return any(
        candidate.asset.sha256 == clip.asset.sha256
        and range_.start_us < clip.framing.end_us
        and clip.framing.start_us < range_.end_us
        for clip in chosen
    )


def _fit_context(
    clip: "CreationClip", edge: int, before: bool, frames: int, fps: int
) -> "CreationClip | None":
    bounded = clip.framing
    observed = clip.event.source_range
    start, end = max(bounded.start_us, observed.start_us), min(bounded.end_us, observed.end_us)
    length = (frames * 1_000_000 + fps - 1) // fps
    # A neighbor contributes only the part on its own side of the highlight.
    if before:
        end = min(end, edge)
        start = max(start, end - length)
        gap = edge - end
    else:
        start = max(start, edge)
        end = min(end, start + length)
        gap = start - edge
    if gap > _MAX_GAP_US or (end - start) * fps < 1_000_000:
        return None
    return replace(clip, source_range=SourceRange(start, end, bounded.duration_us))


def _context(
    center: "CreationClip",
    candidates: Sequence["CreationClip"],
    chosen: Sequence["CreationClip"],
    before: bool,
    frames: int,
    fps: int,
) -> tuple["CreationClip", "CreationClip"] | None:
    if not frames:
        return None
    edge = center.framing.start_us if before else center.framing.end_us
    options = [
        (clip, bounded)
        for clip in candidates
        if clip.event.run_id == center.event.run_id
        and clip.event.event_id != center.event.event_id
        and not any(_CUT.search(fact) for fact in clip.event.observable_facts)
        and (bounded := _fit_context(clip, edge, before, frames, fps)) is not None
        and not _overlaps(bounded, chosen)
    ]
    return max(
        options,
        key=lambda pair: (
            pair[1].framing.end_us if before else -pair[1].framing.start_us,
            _frames(pair[1], fps),
        ),
        default=None,
    )


def _highlight_clip(clip: "CreationClip", fps: int) -> "CreationClip | None":
    from gamingcreator.application.creative_planner import _segment_range

    observed = clip.event.source_range
    if clip.framing.start_us > observed.start_us or clip.framing.end_us < observed.end_us:
        return None
    images = tuple(ref.source_time for ref in clip.source_evidence if ref.kind == "image")

    def fits(candidate: "CreationClip") -> bool:
        frames = _frames(candidate, fps)
        if not frames:
            return False
        rendered = _segment_range(candidate, frames, fps)
        return all(
            source_time_within(point, rendered.start_us, rendered.end_us) for point in images
        )

    original = replace(clip, source_range=None)
    if fits(original):
        return original
    # A clipped-off witness or point-like event may be recovered only in footage
    # the person already framed. Don't move the default analyzed boundaries.
    if (
        clip.source_range is not None
        and any(source_time_within(point, observed.start_us, observed.end_us) for point in images)
        and fits(clip)
    ):
        return clip
    return None


def _reserve_highlights(
    brief: CreativeBrief, candidates: Sequence["CreationClip"], fps: int, score: "Score"
) -> tuple[list["CreationClip"], dict[tuple[str, str], Highlight], list["CreationClip"], int]:
    matches = []
    neighbors = []
    for clip in candidates:
        hint = _matches(clip)
        if hint is None:
            neighbors.append(clip)
            continue
        if (chosen := _highlight_clip(clip, fps)) is not None:
            text = "；".join((hint.label, *clip.event.observable_facts))
            topics = frozenset(
                topic for topic in brief.mandatory_topics if asserted_clause(text, topic)
            )
            matches.append((chosen, hint, topics))

    def rank(
        item: tuple["CreationClip", Highlight, frozenset[str]],
    ) -> tuple[int, int, bool, float]:
        clip, hint, topics = item
        return len(topics), -hint.priority, hint.kind == "fact", score(clip)

    remaining = brief.target_duration * fps
    selected: list[CreationClip] = []
    hints: dict[tuple[str, str], Highlight] = {}
    # Cover distinct requested topics first. Fill remaining slots with other complete
    # highlights before any neighbor can consume their time or overlap their proof.
    covered: set[str] = set()
    ranked = sorted(matches, key=rank, reverse=True)
    for requested_only in (True, False):
        for center, hint, topics in ranked:
            if requested_only and not topics.difference(covered):
                continue
            frames = _frames(center, fps)
            key = (center.event.run_id, center.event.event_id)
            if key in hints or not 0 < frames <= remaining or _overlaps(center, selected):
                continue
            selected.append(center)
            hints[key] = hint
            remaining -= frames
            covered.update(topics)
    return selected, hints, neighbors, remaining


def highlight_cut(
    brief: CreativeBrief, candidates: Sequence["CreationClip"], fps: int, score: "Score"
) -> HighlightCut | None:
    centers, hints, neighbors, remaining = _reserve_highlights(brief, candidates, fps, score)
    if not centers:
        return None
    selected = list(centers)
    roles: dict[int, str] = {}
    lead_ins: list[tuple[int, CreationClip]] = []
    for center in centers:
        hint = hints[(center.event.run_id, center.event.event_id)]
        roles[id(center)] = f"高光 · {hint.label}"
        for before, role in ((True, "铺垫"), (False, "后续画面")):
            allowance = (remaining + 1) // 2 if before else remaining
            context = _context(
                center, neighbors, selected, before, min(_CONTEXT_SECONDS * fps, allowance), fps
            )
            if context is not None:
                original, neighbor = context
                if before:
                    lead_ins.append((len(selected), original))
                selected.append(neighbor)
                roles[id(neighbor)] = role
                remaining -= _frames(neighbor, fps)
    # A missing or very short trailing shot may have left its share unused. Let
    # every center get its turn first, then extend only the same existing lead-in.
    for index, original in lead_ins:
        if not remaining:
            break
        prior = selected[index]
        old_frames = _frames(prior, fps)
        limit = min(_CONTEXT_SECONDS * fps, old_frames + remaining)
        if limit <= old_frames:
            continue
        extended = _fit_context(original, prior.framing.end_us, True, limit, fps)
        if extended is None or _overlaps(extended, selected[:index] + selected[index + 1 :]):
            continue
        remaining -= _frames(extended, fps) - old_frames
        selected[index] = extended
        roles[id(extended)] = roles.pop(id(prior))
    order = {
        run: index for index, run in enumerate(dict.fromkeys(c.event.run_id for c in candidates))
    }
    selected.sort(key=lambda clip: (order[clip.event.run_id], clip.framing.start_us))
    notes = [
        "高光保留已记录的画面依据；原区间容不下见证画面时，只使用已框选的可播放区间。前后镜头来自同一录像。"
    ]
    if len(selected) < 3 * len(hints):
        notes.append("部分高光缺少可用铺垫或后续画面。")
    if remaining:
        notes.append("有明确依据的高光和相邻画面短于目标时长，可补素材或手动加镜头。")
    return HighlightCut(
        StructureAllocation(
            "highlight-evidence",
            "高光精选：按已保存的事件证据取材，保留可用的前后画面",
            [[clip] for clip in selected],
            [_frames(clip, fps) for clip in selected],
            tuple(roles[id(clip)] for clip in selected),
            notes,
        ),
        hints,
    )


def highlight_coverage(
    selection: HighlightCut, segments: Sequence[dict[str, Any]]
) -> dict[str, object]:
    coverage: dict[str, list[int]] = {}
    for index, row in enumerate(segments, 1):
        hint = selection.hints.get((row["runId"], row["eventId"]))
        if hint is None or row.get("role") != f"高光 · {hint.label}":
            continue
        coverage.setdefault(hint.label, []).append(index)
        row["topicUses"] = [
            {
                "topic": hint.label,
                "evidenceKind": hint.kind,
                "observationQuote": hint.quote,
                "rationale": "已保存的素材记录支持这类高光。",
                "sourceStartUs": row["startUs"],
                "sourceEndUs": row["endUs"],
            }
        ]
    return {
        "topicCoverageBasis": "source-matched",
        "topicCoverage": [
            {"topic": label, "status": "source-matched", "shotIndexes": indexes}
            for label, indexes in coverage.items()
        ],
    }
