"""Sandbox publishing: eligibility gates, persisted lifecycle, and no real platform access."""

import json

import pytest

from gamingcreator.infrastructure.sandbox_publisher import SandboxPublisher

PACKAGE = {
    "localChecks": "pass",
    "publicationEligibility": "unverified",
    "profile": {"Platform": "bilibili"},
    "artifacts": {"package.zip": {"sha256": "c" * 64}},
}


def test_lifecycle_is_persisted_and_ends_published(tmp_path):
    publisher = SandboxPublisher(tmp_path)
    record = publisher.submit("a" * 32, PACKAGE, "sandbox")
    assert record["state"] == "submitted" and record["simulation"] is True
    assert record["remoteId"].startswith("sandbox-") and record["platform"] == "bilibili"
    publish_id = record["publishId"]
    assert [publisher.status(publish_id)["state"] for _ in range(4)] == ["submitted"] * 4
    expected = ["submitted", "submitted", "processing", "processing", "published"]
    states = [
        publisher.advance(publish_id, "a" * 32, state, PACKAGE)["state"] for state in expected
    ]
    assert states == ["processing", "processing", "published", "published", "published"]
    saved = json.loads(
        (tmp_path / ".cache/workspace/publishing" / f"{record['publishId']}.json").read_text(
            "utf-8"
        )
    )
    assert [e["state"] for e in saved["events"]] == ["submitted", "processing", "published"]
    assert [r["publishId"] for r in publisher.history("a" * 32)] == [record["publishId"]]


@pytest.mark.parametrize(
    ("package", "target", "error"),
    [
        (PACKAGE, "bilibili", PermissionError),
        (PACKAGE, "ftp", ValueError),
        ({**PACKAGE, "localChecks": "fail"}, "sandbox", ValueError),
        ({**PACKAGE, "publicationEligibility": "blocked"}, "sandbox", ValueError),
    ],
)
def test_refusals_record_nothing(tmp_path, package, target, error):
    publisher = SandboxPublisher(tmp_path)
    with pytest.raises(error):
        publisher.submit("b" * 32, package, target)
    assert publisher.history("b" * 32) == []
    with pytest.raises(ValueError):
        publisher.status("../escape")


def test_concurrent_replay_after_restart_and_rejected_eligibility(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    package_id = "b" * 32
    package = {**PACKAGE, "artifacts": {"package.zip": {"sha256": "d" * 64}}}

    def simulate(_):
        return SandboxPublisher(tmp_path).submit(package_id, package, "sandbox")

    with ThreadPoolExecutor(max_workers=6) as workers:
        records = list(workers.map(simulate, range(12)))
    assert all(row == records[0] for row in records)
    publisher = SandboxPublisher(tmp_path)
    publish_id = records[0]["publishId"]

    def advance(_):
        return SandboxPublisher(tmp_path).advance(publish_id, package_id, "submitted", package)

    with ThreadPoolExecutor(max_workers=6) as workers:
        advanced = list(workers.map(advance, range(12)))
    assert all(item["state"] == "processing" for item in advanced)
    assert publisher.status(publish_id)["state"] == "processing"
    assert simulate(None)["state"] == "processing"
    final = publisher.advance(publish_id, package_id, "processing", package)
    assert final["state"] == "published"
    assert simulate(None) == final
    assert publisher.history(package_id) == [final]
    assert len(final["events"]) == 3
    for changed in [
        {"publicationEligibility": "blocked"},
        {"localChecks": "unknown"},
        {"artifacts": {"package.zip": {"sha256": "f" * 64}}},
        {"profile": {"Platform": "douyin"}},
    ]:
        with pytest.raises(ValueError):
            publisher.submit(package_id, {**package, **changed}, "sandbox")
    with pytest.raises(PermissionError):
        publisher.submit(package_id, package, "douyin")
    assert publisher.history(package_id) == [final]
    assert publisher.submit("c" * 32, package, "sandbox")["publishId"] != publish_id


def test_reuse_original_random_id_history_without_rewriting_it(tmp_path):
    import hashlib

    publisher = SandboxPublisher(tmp_path)
    source = "a" * 32
    old = "b" * 32
    record = publisher.submit(source, PACKAGE, "sandbox")
    original = publisher.root / (record["publishId"] + ".json")
    record.update(
        schemaVersion="sandbox-publish-v1",
        publishId=old,
        remoteId="sandbox-" + hashlib.sha256(f"{source}:{old}".encode()).hexdigest()[:12],
    )
    del record["archiveSha256"]
    original.unlink()
    legacy = publisher.root / (old + ".json")
    raw = json.dumps(record)
    legacy.write_text(raw, encoding="utf-8")
    assert SandboxPublisher(tmp_path).submit(source, PACKAGE, "sandbox") == record
    with pytest.raises(ValueError, match="仅可查看"):
        publisher.advance(old, source, "submitted", PACKAGE)
    assert publisher.status(old) == record
    assert legacy.read_text(encoding="utf-8") == raw
    assert publisher.history(source) == [record]


def test_corrupt_current_receipt_is_not_reset_or_duplicated(tmp_path):
    publisher = SandboxPublisher(tmp_path)
    package_id = "a" * 32
    record = publisher.submit(package_id, PACKAGE, "sandbox")
    path = publisher.root / (record["publishId"] + ".json")
    record["simulation"] = False
    raw = json.dumps(record)
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(ValueError):
        publisher.submit(package_id, PACKAGE, "sandbox")
    with pytest.raises(ValueError):
        publisher.status(record["publishId"])
    with pytest.raises(ValueError):
        publisher.history(package_id)
    assert path.read_text(encoding="utf-8") == raw
    assert list(publisher.root.glob("*.json")) == [path]


def test_empty_history_is_read_only_and_changed_archives_do_not_advance(tmp_path):
    publisher = SandboxPublisher(tmp_path)
    package_id = "a" * 32
    assert not publisher.history(package_id)
    assert not publisher.root.exists()
    with pytest.raises(ValueError, match="归档摘要"):
        publisher.submit(package_id, {**PACKAGE, "artifacts": {}}, "sandbox")
    record = publisher.submit(package_id, PACKAGE, "sandbox")
    publish_id = record["publishId"]
    path = publisher.root / f"{publish_id}.json"
    original = path.read_bytes()
    for change in [
        {"publicationEligibility": "blocked"},
        {"localChecks": "fail"},
        {"profile": {"Platform": "douyin"}},
        {"artifacts": {"package.zip": {"sha256": "f" * 64}}},
    ]:
        with pytest.raises(ValueError):
            publisher.advance(publish_id, package_id, "submitted", {**PACKAGE, **change})
    for expected in ("unknown", "processing", "published"):
        with pytest.raises(ValueError):
            publisher.advance(publish_id, package_id, expected, PACKAGE)
    with pytest.raises(ValueError):
        publisher.advance(publish_id, "b" * 32, "submitted", PACKAGE)
    assert path.read_bytes() == original and publisher.status(publish_id) == record
