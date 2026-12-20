"""Game knowledge entries: versioned, source-cited text a person adds (no model, no crawling).

An entry is immutable. Editing creates a new entry that names the one it replaces, so every
earlier version stays readable and every quoted sentence can be traced to its source.
"""

import hashlib
import json
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any

SOURCE_KINDS = {"official": "官方说明", "wiki": "Wiki/攻略站", "user": "用户资料"}
LIMITS = {"game": 100, "title": 100, "text": 20000, "sourceLabel": 200}


def _clean(value: object, field: str) -> str:
    if isinstance(value, str):
        value = value.replace("\r\n", "\n").replace("\r", "\n")
    if not isinstance(value, str) or not value.strip() or len(value) > LIMITS[field]:
        raise ValueError(f"{field} 需为1–{LIMITS[field]}字。")
    if any(unicodedata.category(c).startswith("C") and c not in "\n\t" for c in value):
        raise ValueError(f"{field} 含不支持的控制字符。")
    return value.strip()


def new_entry(
    value: object, created_at: str, *, web: dict[str, str] | None = None
) -> dict[str, Any]:
    if (
        not isinstance(value, dict)
        or not {"game", "title", "text", "sourceKind", "sourceLabel"} <= set(value)
        or set(value) - {"game", "title", "text", "sourceKind", "sourceLabel", "replaces"}
    ):
        raise ValueError("知识条目字段不完整。")
    if value["sourceKind"] not in SOURCE_KINDS:
        raise ValueError("来源类型只能是官方说明、Wiki/攻略站或用户资料。")
    replaces = value.get("replaces")
    if replaces is not None and (
        not isinstance(replaces, str) or re.fullmatch(r"[0-9a-f]{64}", replaces) is None
    ):
        raise ValueError("替换的条目编号无效。")
    entry: dict[str, Any] = {
        "schemaVersion": "game-knowledge-v1",
        "game": _clean(value["game"], "game"),
        "title": _clean(value["title"], "title"),
        "text": _clean(value["text"], "text"),
        "source": {
            "kind": value["sourceKind"],
            "label": _clean(value["sourceLabel"], "sourceLabel"),
        },
        "replaces": replaces,
        "createdAt": created_at,
    }
    if web is not None:
        entry["web"] = web
    entry["entryId"] = hashlib.sha256(
        json.dumps(entry, ensure_ascii=False, sort_keys=True).encode("utf-8")
    ).hexdigest()
    return entry


def is_valid(entry: object) -> bool:
    """A stored entry whose fields are complete and whose ID is the hash of its content."""
    if not isinstance(entry, dict) or not isinstance(entry.get("source"), dict):
        return False
    if not all(isinstance(entry.get(k), str) for k in ("game", "title", "text", "createdAt")):
        return False
    body = {k: v for k, v in entry.items() if k != "entryId"}
    digest = hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8"))
    return entry.get("entryId") == digest.hexdigest()


def current(entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Latest versions only: an entry named by another entry's ``replaces`` is history."""
    replaced = {e["replaces"] for e in entries if e.get("replaces")}
    return [e for e in entries if e["entryId"] not in replaced]


def history(entries: list[dict[str, Any]], entry_id: str) -> list[dict[str, Any]]:
    by_id = {e["entryId"]: e for e in entries}
    chain, seen = [], set()
    while entry_id in by_id and entry_id not in seen:
        seen.add(entry_id)
        chain.append(by_id[entry_id])
        entry_id = by_id[entry_id].get("replaces") or ""
    return chain


def citation_versions(entries: list[dict[str, Any]], entry_id: str) -> dict[str, Any]:
    """Follow only unambiguous same-game revisions of this exact frozen source."""
    entry = next((row for row in entries if row["entryId"] == entry_id), None)
    result = {"entry": entry, "newer": None, "ambiguous": False}
    if entry is None:
        return result
    successors: dict[str, list[dict[str, Any]]] = {}
    for row in entries:
        if row.get("replaces"):
            successors.setdefault(row["replaces"], []).append(row)
    seen = {entry_id}
    while children := successors.get(entry_id):
        if (
            len(children) != 1
            or children[0]["game"] != entry["game"]
            or children[0]["entryId"] in seen
        ):
            return {"entry": entry, "newer": None, "ambiguous": True}
        result["newer"] = children[0]
        entry_id = children[0]["entryId"]
        seen.add(entry_id)
    return result


def query_words(query: str) -> list[str]:
    return [w for w in re.split(r"[\s,，、；;]+", query.casefold()) if w]


def search(entries: list[dict[str, Any]], game: str, query: str) -> list[dict[str, Any]]:
    """Current entries of one game ranked by how often the query's words occur (title ×3)."""
    words = query_words(query)
    results = []
    for entry in current([e for e in entries if e["game"].casefold() == game.casefold()]):
        title, text = entry["title"].casefold(), entry["text"].casefold()
        score = sum(3 * title.count(w) + text.count(w) for w in words) if words else 1
        if score:
            results.append({**entry, "score": score, "citation": citation(entry)})
    return sorted(results, key=lambda e: (-e["score"], e["createdAt"]), reverse=False)


def citation(entry: dict[str, Any]) -> str:
    return f"（来源：{SOURCE_KINDS[entry['source']['kind']]}·{entry['source']['label']}，{entry['createdAt'][:10]}）"


def compare_entries(entries: list[dict[str, Any]], before_id: str, after_id: str) -> dict[str, Any]:
    """Read-only line comparison of two registered entries; no semantic claims."""
    by_id = {entry["entryId"]: entry for entry in entries}
    if before_id not in by_id or after_id not in by_id:
        raise ValueError("对比条目不存在。")
    before, after = by_id[before_id], by_id[after_id]
    if before["game"].casefold() != after["game"].casefold():
        raise ValueError("只能对比同一个游戏的知识条目。")
    old_lines = before["text"].splitlines(keepends=True)
    new_lines = after["text"].splitlines(keepends=True)
    rows: list[dict[str, str]] = []
    for kind, start_old, end_old, start_new, end_new in SequenceMatcher(
        None, old_lines, new_lines
    ).get_opcodes():
        if kind == "equal":
            rows.extend({"kind": "equal", "text": line} for line in old_lines[start_old:end_old])
        else:
            rows.extend({"kind": "removed", "text": line} for line in old_lines[start_old:end_old])
            rows.extend({"kind": "added", "text": line} for line in new_lines[start_new:end_new])
    return {
        "schemaVersion": "game-knowledge-comparison-v1",
        "before": {**before, "citation": citation(before)},
        "after": {**after, "citation": citation(after)},
        "sameText": before["text"] == after["text"],
        "rows": rows,
    }


def planning_knowledge(
    entries: list[dict[str, Any]], game: str, topics: tuple[str, ...], objective: str
) -> list[dict[str, Any]]:
    """Bounded verbatim context, using the existing literal title-weighted search."""
    query = " ".join((*topics, objective)).strip()
    if not query_words(query):
        return []
    matches = sorted(
        search(entries, game, query),
        key=lambda e: (-e["score"], e["createdAt"], e["entryId"]),
    )[:3]
    selected = []
    for entry in matches:
        text = entry["text"]
        folded = text.casefold()
        # Map each casefold character index back to the original string index (R14).
        origin = []
        for index, char in enumerate(text):
            origin.extend([index] * len(char.casefold()))
        hits = []
        for word in query_words(query):
            pos = folded.find(word)
            if pos >= 0 and pos < len(origin):
                hits.append(origin[pos])
        hit = min(hits) if hits else 0
        start = max(0, hit - 100)
        selected.append(
            {
                **{key: entry[key] for key in ("entryId", "title", "source", "createdAt")},
                "text": text[start : start + 400],
            }
        )
    return selected


def director_knowledge(
    entries: list[dict[str, Any]], game: str, query: str
) -> list[dict[str, Any]]:
    """Rank short passages by distinct terms shared with the script, one passage per source."""
    import math
    from collections import Counter

    def terms(text: str) -> set[str]:
        result = set()
        for word in re.findall(r"[一-鿿]+|[a-z0-9]+", text.casefold()):
            if word.isascii():
                result.add(word)
            else:
                for size in (2, 3):
                    result.update(word[i : i + size] for i in range(len(word) - size + 1))
        return result

    wanted = terms(query) - terms(game)
    if not wanted:
        return []
    passages = []
    counts: Counter[str] = Counter()
    for entry in current([e for e in entries if e["game"].casefold() == game.casefold()]):
        for start in range(0, len(entry["text"]), 300):
            excerpt = entry["text"][start : start + 400]
            matches = terms(excerpt) & wanted
            if matches:
                passages.append((entry, excerpt, matches))
                counts.update(matches)
    ranked = []
    for entry, excerpt, matches in passages:
        score = sum(math.log1p(len(passages) / counts[w]) * min(3, len(w)) for w in sorted(matches))
        ranked.append((score, entry, excerpt))
    found: dict[str, dict[str, Any]] = {}
    for _, entry, excerpt in sorted(ranked, key=lambda item: -item[0]):
        found.setdefault(
            entry["entryId"],
            {
                "entryId": entry["entryId"],
                "title": entry["title"],
                "text": excerpt,
                "source": entry["source"]["label"],
            },
        )
        if len(found) == 3:
            break
    return list(found.values())
