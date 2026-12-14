"""Local game-knowledge files: one immutable JSON file per entry, never overwritten."""

import json
import re
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from gamingcreator.application.knowledge import is_valid, new_entry
from gamingcreator.infrastructure.local_files import read_bounded, write_exclusive_text
from gamingcreator.infrastructure.local_paths import is_link

MAX_ENTRIES = 5000
MAX_ENTRY_BYTES = 256_000


class KnowledgeStore:
    def __init__(self, repository: Path) -> None:
        self.root = repository.resolve() / ".cache/workspace/knowledge"

    def _directory(self) -> Path:
        # Check before creating, so a linked .cache never gets a folder made on its target.
        if any(is_link(p) for p in (self.root, *self.root.parents) if p.exists()):
            raise ValueError("知识库目录不能使用链接。")
        self.root.mkdir(parents=True, exist_ok=True)
        return self.root

    def entries(self) -> list[dict[str, Any]]:
        return self._window()[0]

    def citation_entries(self, entry_id: str) -> tuple[list[dict[str, Any]], bool]:
        """Pin the immutable cited file even when it predates the bounded search window."""
        if not re.fullmatch(r"[0-9a-f]{64}", entry_id):
            raise ValueError("引用版本编号无效。")
        entries, incomplete = self._window()
        if not any(entry["entryId"] == entry_id for entry in entries):
            original = self._read_entry(self.root / f"{entry_id}.json")
            if original is not None:
                entries.append(original)
        return entries, incomplete

    @staticmethod
    def _read_entry(path: Path) -> dict[str, Any] | None:
        if is_link(path) or not path.is_file():
            return None
        try:
            entry = json.loads(read_bounded(path, MAX_ENTRY_BYTES).decode("utf-8"))
        except (OSError, ValueError, UnicodeError):
            return None
        if isinstance(entry, dict) and is_valid(entry) and entry["entryId"] == path.stem:
            return entry
        return None

    def _window(self) -> tuple[list[dict[str, Any]], bool]:
        directory = self._directory()
        incomplete = False
        # Newest files first, so a cap never drops the latest versions of an entry.
        ranked: list[tuple[float, Path]] = []
        for path in directory.glob("*.json"):
            try:
                ranked.append((path.lstat().st_mtime, path))
            except OSError:
                # A file may disappear between glob and stat.
                incomplete = True
                continue
        ranked.sort(key=lambda item: item[0], reverse=True)
        loaded = []
        for _, path in ranked[:MAX_ENTRIES]:
            if (entry := self._read_entry(path)) is not None:
                loaded.append(entry)
        return loaded, incomplete or len(loaded) < len(ranked)

    def add(self, value: object, *, web: dict[str, str] | None = None) -> dict[str, Any]:
        entry = new_entry(value, datetime.now(UTC).isoformat(), web=web)
        if entry["replaces"] is not None:
            entries = self.entries()
            previous = next((e for e in entries if e["entryId"] == entry["replaces"]), None)
            if previous is None or previous["game"] != entry["game"]:
                raise ValueError("要替换的条目不存在或不属于同一个游戏。")
            if any(e.get("replaces") == entry["replaces"] for e in entries):
                # Replacing an old version again would leave two "latest" entries side by side.
                raise ValueError("这个条目已经有更新的版本，请在最新版本上修改。")
        target = self._directory() / f"{entry['entryId']}.json"
        write_exclusive_text(target, json.dumps(entry, ensure_ascii=False, indent=2) + "\n")
        return entry
