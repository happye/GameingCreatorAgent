"""Publishing adapter boundary with a local sandbox target only.

The sandbox walks a verified package through submitted → processing → published on this machine
so the publishing flow (eligibility, persisted status, status retrieval, retry after failure)
can be exercised. It never uploads anything and never contacts a platform. Real platform
targets require official access, account permission and the user's explicit approval first.
"""

import hashlib
import json
import re
from datetime import UTC, datetime
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

from gamingcreator.infrastructure.local_files import MAX_JSON_BYTES, read_bounded
from gamingcreator.infrastructure.local_paths import is_link

# HTTP writers already hold CreationJobs.root_writer across review + package
# verification. Serialize direct in-process adapter calls as well.
_WRITE = RLock()
STATES = ("submitted", "processing", "published")
REAL_TARGETS = {"bilibili", "douyin", "kuaishou", "xiaohongshu"}
_RECORD_FIELDS = {
    "schemaVersion",
    "publishId",
    "packageJobId",
    "platform",
    "target",
    "remoteId",
    "state",
    "events",
    "simulation",
    "note",
    "archiveSha256",
}


def _unique_fields(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("模拟发布记录含重复字段。")
    return result


def _invalid_number(value: str) -> object:
    raise ValueError("模拟发布记录含无效数字。")


def _archive_digest(value: object) -> bool:
    return isinstance(value, str) and re.fullmatch(r"[a-f0-9]{64}", value) is not None


class SandboxPublisher:
    def __init__(self, repository: Path) -> None:
        self.root = repository.resolve() / ".cache/workspace/publishing"

    def _directory(self) -> Path:
        if any(is_link(p) for p in (self.root, *self.root.parents)):
            raise ValueError("发布记录目录不能使用链接。")
        return self.root

    def _path(self, publish_id: str) -> Path:
        if re.fullmatch(r"[0-9a-f]{32}", publish_id) is None:
            raise ValueError("无效发布记录编号。")
        path = self._directory() / f"{publish_id}.json"
        if is_link(path):
            raise ValueError("发布记录不能使用链接。")
        return path

    @staticmethod
    def _identifier(package_job_id: str) -> str:
        if re.fullmatch(r"[0-9a-f]{32}", package_job_id) is None:
            raise ValueError("无效平台包编号。")
        return hashlib.sha256(f"sandbox:v2:{package_job_id}".encode()).hexdigest()[:32]

    @staticmethod
    def _save(path: Path, record: dict[str, Any]) -> None:
        body = (json.dumps(record, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        if len(body) > MAX_JSON_BYTES:
            raise ValueError("模拟发布记录超出容量上限，原文件未改动。")
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(f".{uuid4().hex}.partial")
        try:
            with temporary.open("xb") as stream:
                stream.write(body)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)

    def _read(self, publish_id: str) -> dict[str, Any]:
        path = self._path(publish_id)
        try:
            record: dict[str, Any] = json.loads(
                read_bounded(path).decode("utf-8"),
                object_pairs_hook=_unique_fields,
                parse_constant=_invalid_number,
            )
        except (ValueError, RecursionError) as error:
            raise ValueError("模拟发布记录无法核对，原文件未改动。") from error
        if not isinstance(record, dict) or not isinstance(record.get("packageJobId"), str):
            raise ValueError("发布记录与编号不符。")
        package_id = record["packageJobId"]
        expected = self._identifier(package_id)
        events = record.get("events")
        state = record.get("state")
        if (
            record.keys() - _RECORD_FIELDS
            or not isinstance(record.get("note", ""), str)
            or record.get("publishId") != publish_id
            or record.get("simulation") is not True
            or record.get("target") != "sandbox"
            or not isinstance(record.get("platform"), str)
            or record["platform"] not in REAL_TARGETS
            or record.get("schemaVersion") not in ("sandbox-publish-v1", "sandbox-publish-v2")
            or (
                record["schemaVersion"] == "sandbox-publish-v2"
                and (expected != publish_id or not _archive_digest(record.get("archiveSha256")))
            )
            or (
                record["schemaVersion"] == "sandbox-publish-v1"
                and (expected == publish_id or "archiveSha256" in record)
            )
            or record.get("remoteId")
            != "sandbox-" + hashlib.sha256(f"{package_id}:{publish_id}".encode()).hexdigest()[:12]
            or state not in STATES
            or not isinstance(events, list)
            or len(events) != STATES.index(state) + 1
            or any(
                not isinstance(event, dict)
                or set(event) != {"at", "state"}
                or event.get("state") != STATES[i]
                or not isinstance(event.get("at"), str)
                for i, event in enumerate(events)
            )
        ):
            raise ValueError("发布记录与编号不符。")
        return record

    @staticmethod
    def _package_identity(package: dict[str, Any], target: str) -> tuple[str, str]:
        if target in REAL_TARGETS:
            raise PermissionError(
                "真实平台发布尚未接入：需要官方开放接口、账号授权和你的明确同意。现在只能用沙箱模拟。"
            )
        if target != "sandbox":
            raise ValueError("发布目标只能是 sandbox（本机模拟）。")
        if package.get("localChecks") != "pass":
            raise ValueError("发布包的本地检查未通过，不能发布。")
        if package.get("publicationEligibility") == "blocked":
            raise ValueError("发布包被标记为不可发布（例如素材仅供测试），不能发布。")
        platform = package.get("profile", {}).get("Platform")
        if platform not in REAL_TARGETS:
            raise ValueError("无效的平台包来源。")
        digest = package.get("artifacts", {}).get("package.zip", {}).get("sha256")
        if not _archive_digest(digest):
            raise ValueError("缺少有效的平台包归档摘要。")
        return platform, digest

    def submit(self, package_job_id: str, package: dict[str, Any], target: str) -> dict[str, Any]:
        platform, digest = self._package_identity(package, target)
        publish_id = self._identifier(package_job_id)
        previous: dict[str, Any] | None
        with _WRITE:
            path = self._path(publish_id)
            if path.exists():
                previous = self._read(publish_id)
            else:
                # Pre-v2 records used random IDs. Never duplicate or rewrite them.
                history = self.history(package_job_id)
                previous = history[-1] if history else None
            if previous:
                if (
                    previous["platform"] != platform
                    or previous["packageJobId"] != package_job_id
                    or (
                        previous["schemaVersion"] == "sandbox-publish-v2"
                        and previous.get("archiveSha256") != digest
                    )
                ):
                    raise ValueError("原模拟发布记录与当前平台包不符。")
                return previous
            return self._create(package_job_id, publish_id, platform, digest)

    def _create(
        self, package_job_id: str, publish_id: str, platform: str, digest: str
    ) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        record = {
            "schemaVersion": "sandbox-publish-v2",
            "archiveSha256": digest,
            "publishId": publish_id,
            "packageJobId": package_job_id,
            "platform": platform,
            "target": "sandbox",
            "remoteId": "sandbox-"
            + hashlib.sha256(f"{package_job_id}:{publish_id}".encode()).hexdigest()[:12],
            "state": "submitted",
            "events": [{"state": "submitted", "at": now}],
            "simulation": True,
            "note": "本机模拟：未上传任何文件，未连接任何平台。",
        }
        self._save(self._path(publish_id), record)
        return record

    def status(self, publish_id: str) -> dict[str, Any]:
        """A status read must never mutate state, even on refresh or HEAD."""
        with _WRITE:
            return self._read(publish_id)

    def advance(
        self,
        publish_id: str,
        package_job_id: str,
        expected_state: str,
        package: dict[str, Any],
    ) -> dict[str, Any]:
        """Perform one compare-and-set step. A replay cannot consume another step."""
        if expected_state not in STATES:
            raise ValueError("模拟发布起始状态无效。")
        platform, digest = self._package_identity(package, "sandbox")
        with _WRITE:
            record = self._read(publish_id)
            if record["packageJobId"] != package_job_id:
                raise ValueError("模拟记录不属于这个平台包。")
            if record["schemaVersion"] != "sandbox-publish-v2" or not record.get("archiveSha256"):
                raise ValueError("旧模拟记录没有可核对的归档摘要，仅可查看。")
            if record["platform"] != platform or record["archiveSha256"] != digest:
                raise ValueError("平台或归档摘要与原模拟记录不符，未推进。")
            current = STATES.index(record["state"])
            if current < STATES.index(expected_state):
                raise ValueError("本机模拟状态与预期不符，请刷新核对。")
            if record["state"] != expected_state or record["state"] == "published":
                return record
            record["state"] = STATES[current + 1]
            record["events"].append({"state": record["state"], "at": datetime.now(UTC).isoformat()})
            self._save(self._path(publish_id), record)
            return record

    def history(self, package_job_id: str) -> list[dict[str, Any]]:
        expected = self._identifier(package_job_id)
        records = []
        for path in sorted(self._directory().glob("*.json")):
            try:
                record = self._read(path.stem)
            except (OSError, ValueError):
                if path.stem == expected:
                    raise ValueError("当前平台包的模拟记录损坏，不能重建。") from None
                continue
            if record["packageJobId"] == package_job_id:
                records.append(record)
        return sorted(records, key=lambda r: r["events"][0]["at"])
