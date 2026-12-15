"""Local audit export must not pass through or discard untrusted JSONL rows."""

import csv
import io
import json

import pytest
from test_enterprise import PROJECT, TEAM
from test_inspection_http import get, workspace

from gamingcreator.application.enterprise import apply_review
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.ui.creation_jobs import CreationJobs

REVIEW = {
    "kind": "review",
    "at": "2026-11-01T12:00:00+00:00",
    "projectId": PROJECT,
    "packageJobId": "a" * 32,
    "actor": "小编",
    "actorSelfReported": True,
    "action": "submit",
    "state": "pending",
    "comment": "请审",
    "brandIssues": [],
    "note": "操作人姓名自报，不是登录账号",
}


@pytest.fixture
def jobs(tmp_path):
    (tmp_path / PROJECT).mkdir(parents=True)
    (tmp_path / PROJECT / "timeline.sqlite3").touch()
    return CreationJobs(tmp_path)


def _row(**changes):
    return json.dumps({**REVIEW, **changes}, ensure_ascii=False).encode()


def _refused(jobs):
    for fmt in ("json", "csv"):
        with pytest.raises(AppError, match="审计") as caught:
            jobs.export_audit(PROJECT, fmt)
        assert caught.value.code == "enterprise.audit_invalid"
        assert caught.value.exit_code == ExitCode.STORAGE


@pytest.mark.parametrize(
    "invalid",
    [
        b"{",
        b"[]",
        b"null",
        b"{}",
        b" ",
        b"\xff",
        b'{"projectId":"artifacts/other",' + _row()[1:],
        _row(projectId="artifacts/other"),
        _row(actorSelfReported=False),
        _row(actorSelfReported=1),
        _row(actor=["小编"]),
        _row(actor=" "),
        _row(at="??"),
        _row(action="approve"),
        _row(action="reject", state="rejected", comment=""),
        _row(action="approve", state="approved", brandIssues=["缺少品牌词"]),
        _row(kind="other"),
        _row(packageJobId="../out"),
        _row(brandIssues="bad"),
        _row(comment=float("nan")),
        _row(comment=float("inf")),
        _row(comment=3),
        _row(note="登录账号"),
        _row(unexpected="不可导出"),
        _row().replace("请审".encode(), b"\\ud800"),
        _row(comment="冲突意见"),
    ],
)
def test_invalid_row_aborts_both_exports_and_is_preserved(jobs, invalid):
    path = jobs._audit_path(PROJECT)
    raw = _row() + b"\n" + invalid + b"\n" + _row(at="2026-12-01T01:02:03Z") + b"\n"
    path.write_bytes(raw)
    _refused(jobs)
    assert path.read_bytes() == raw


def test_bad_team_snapshot_or_nested_duplicate_is_not_exported(jobs):
    jobs.set_team(PROJECT, TEAM, "老板")
    path = jobs._audit_path(PROJECT)
    good = path.read_bytes()
    for bad in (
        good.replace(b'"role": "owner"', b'"role": "visitor", "role": "owner"'),
        good.replace(b'"role": "owner"', b'"role": []'),
        good.replace(b'"before": null', b'"before": {}'),
        good.replace(b'"action": "set_team"', b'"action": "submit"'),
        good.replace(b'"actor": ', b'"actor": "x", "other": '),
    ):
        assert bad != good
        path.write_bytes(bad)
        _refused(jobs)
        assert path.read_bytes() == bad


def test_project_claim_cannot_override_a_known_foreign_package(jobs):
    path = jobs._audit_path(PROJECT)
    path.write_bytes(_row())
    package = jobs.jobs / REVIEW["packageJobId"]
    package.mkdir()
    jobs.save(package / "status.json", {"kind": "package", "projectId": "artifacts/other"})
    _refused(jobs)


def test_valid_legacy_review_and_owner_transfer(jobs):
    assert jobs.audit_rows(PROJECT) == []
    jobs.set_team(PROJECT, TEAM, "老板")
    jobs.set_team(PROJECT, {"members": [{"name": "新负责人", "role": "owner"}]}, "老板")
    path = jobs._audit_path(PROJECT)
    raw = path.read_bytes() + _row(comment="手工\u2028复核") + b"\r\n"
    path.write_bytes(raw)
    rows = json.loads(jobs.export_audit(PROJECT, "json")[0])["rows"]
    assert len(rows) == 3 and {**REVIEW, "comment": "手工\u2028复核"} in rows
    csv_rows = list(csv.DictReader(io.StringIO(jobs.export_audit(PROJECT, "csv")[0])))
    assert len(csv_rows) == 3 and all(row["projectId"] == PROJECT for row in csv_rows)
    assert path.read_bytes() == raw


def test_legacy_review_fills_gaps_but_does_not_hide_a_bad_log(jobs):
    package = jobs.jobs / REVIEW["packageJobId"]
    package.mkdir()
    jobs.save(package / "status.json", {"kind": "package", "projectId": PROJECT})
    old = apply_review(TEAM, None, "小编", "submit", "请审", [], REVIEW["at"])
    legacy = jobs.root / "reviews" / (package.name + ".json")
    legacy.parent.mkdir()
    jobs.save(legacy, old)
    assert jobs.audit_rows(PROJECT) == [{**REVIEW, "state": "unbound"}]
    path = jobs._audit_path(PROJECT)
    path.write_bytes(_row())
    assert jobs.audit_rows(PROJECT) == [REVIEW]
    path.write_bytes(_row() + b"\n{")
    _refused(jobs)


@pytest.mark.parametrize("mode", ["symlink", "hardlink", "directory"])
def test_non_regular_or_aliased_audit_is_not_read(jobs, mode):
    path = jobs._audit_path(PROJECT)
    target = jobs.repository / "other.jsonl"
    target.write_bytes(_row())
    if mode == "symlink":
        try:
            path.symlink_to(target)
        except OSError:
            pytest.skip("Symlink creation unavailable")
    elif mode == "hardlink":
        path.hardlink_to(target)
    else:
        path.mkdir()
    _refused(jobs)
    assert target.read_bytes() == _row()


def test_audit_http_conflict_never_starts_a_download(jobs):
    path = jobs._audit_path(PROJECT)
    raw = _row() + b"\n" + _row(projectId="artifacts/other", comment="foreign-secret")
    path.write_bytes(raw)
    with workspace(jobs.repository) as base:
        for fmt in ("json", "csv"):
            route = f"/api/enterprise/audit?projectId={PROJECT}&format={fmt}"
            for method in ("GET", "HEAD"):
                status, headers, response = get(base, route, method=method)
                assert status == 409 and "Content-Disposition" not in headers
                if method == "GET":
                    assert json.loads(response)["code"] == "enterprise.audit_invalid"
                    assert b"foreign-secret" not in response
                else:
                    assert response == b""
    assert path.read_bytes() == raw


@pytest.mark.parametrize("change", [{"comment": "另一条意见"}, {"brandIssues": ["不同品牌词"]}])
def test_log_must_agree_with_surviving_review_even_when_history_is_unbound(jobs, change):
    package = jobs.jobs / REVIEW["packageJobId"]
    package.mkdir()
    jobs.save(package / "status.json", {"kind": "package", "projectId": PROJECT})
    old = apply_review(TEAM, None, "小编", "submit", "请审", [], REVIEW["at"])
    legacy = jobs.root / "reviews" / (package.name + ".json")
    legacy.parent.mkdir()
    jobs.save(legacy, old)
    path = jobs._audit_path(PROJECT)
    path.write_bytes(_row(**change))
    before = path.read_bytes(), legacy.read_bytes()
    _refused(jobs)
    assert before == (path.read_bytes(), legacy.read_bytes())
    path.write_bytes(_row())
    assert jobs.audit_rows(PROJECT) == [REVIEW]


def test_log_cannot_borrow_another_packages_status_in_the_same_project(jobs):
    path = jobs._audit_path(PROJECT)
    path.write_bytes(_row())
    package = jobs.jobs / REVIEW["packageJobId"]
    package.mkdir()
    jobs.save(package / "status.json", {"kind": "package", "projectId": PROJECT, "jobId": "f" * 32})
    _refused(jobs)


@pytest.mark.parametrize(
    "changes", [{"at": "not-a-date"}, {"comment": "x" * 1001}, {"comment": "\ud800"}]
)
def test_fallback_review_without_log_still_checks_export_fields(jobs, changes):
    package = jobs.jobs / REVIEW["packageJobId"]
    package.mkdir()
    jobs.save(package / "status.json", {"kind": "package", "projectId": PROJECT})
    old = apply_review(TEAM, None, "小编", "submit", "审核", [], REVIEW["at"])
    old["events"][0].update(changes)
    path = jobs.root / "reviews" / (package.name + ".json")
    path.parent.mkdir()
    original = json.dumps(old).encode()
    path.write_bytes(original)
    _refused(jobs)
    assert path.read_bytes() == original


@pytest.mark.parametrize(
    "changes",
    [
        {"archiveSha256": None},
        {"packageReceiptSha256": "A" * 64},
        {"archiveSha256": "f" * 63},
        {"other": "extra"},
        {},
    ],
)
def test_v2_review_only_requires_complete_binding_even_with_a_recomputed_hash(jobs, changes):
    from gamingcreator.ui import package_reviews

    package = jobs.jobs / REVIEW["packageJobId"]
    package.mkdir()
    jobs.save(
        package / "status.json", {"kind": "package", "projectId": PROJECT, "jobId": package.name}
    )
    review = apply_review(TEAM, None, "小编", "submit", "请审", [], REVIEW["at"])
    scope = {"projectId": PROJECT, "packageJobId": package.name}
    binding = {**scope, "archiveSha256": "a" * 64, "packageReceiptSha256": "b" * 64}
    package_reviews.save(jobs, binding, review)
    assert jobs.audit_rows(PROJECT) == [REVIEW]
    bad = {**binding, **changes} if changes else scope
    package_reviews.save(jobs, bad, review)
    path = jobs.root / "reviews" / "v2" / (package.name + ".json")
    original = path.read_bytes()
    _refused(jobs)
    assert path.read_bytes() == original


def test_audit_cross_checks_available_status_and_package_receipt_but_needs_no_media(jobs):
    import hashlib

    from gamingcreator.ui import package_reviews

    package = jobs.jobs / REVIEW["packageJobId"]
    result = package / "result"
    result.mkdir(parents=True)
    receipt = result / "receipt.json"
    jobs.save(receipt, {"jobId": package.name, "files": {"package.zip": "a" * 64}})
    digest = hashlib.sha256(receipt.read_bytes()).hexdigest()
    status = package / "status.json"
    state = {"kind": "package", "projectId": PROJECT, "resultReceiptSha256": digest}
    jobs.save(status, state)
    review = apply_review(TEAM, None, "小编", "submit", "请审", [], REVIEW["at"])
    binding = {
        "projectId": PROJECT,
        "packageJobId": package.name,
        "archiveSha256": "a" * 64,
        "packageReceiptSha256": digest,
    }
    package_reviews.save(jobs, binding, review)
    assert jobs.audit_rows(PROJECT) == [REVIEW]
    status.write_bytes(b'{"projectId":"artifacts/other",' + status.read_bytes()[1:])
    _refused(jobs)
    jobs.save(status, {**state, "resultReceiptSha256": "b" * 64})
    _refused(jobs)
    jobs.save(status, state)
    package_reviews.save(jobs, {**binding, "archiveSha256": "b" * 64}, review)
    _refused(jobs)
    package_reviews.save(jobs, binding, review)
    receipt.write_bytes(receipt.read_bytes() + b" ")
    _refused(jobs)
    receipt.unlink()
    assert jobs.audit_rows(PROJECT) == [REVIEW]
