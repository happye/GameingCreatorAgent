"""Approvals only apply to the package and pending sequence the operator actually saw."""

import json

import pytest
from test_creation_publication import rendered, service  # noqa: F401
from test_enterprise import PROJECT, TEAM, make_package
from test_inspection_http import workspace

from gamingcreator.application.enterprise import apply_review
from gamingcreator.domain.errors import AppError
from gamingcreator.ui.package_reviews import fingerprint


def _legacy(jobs, package_id, *, approved):
    old = apply_review(TEAM, None, "小编", "submit", "旧意见", [], "2026-12-01T12:00:00Z")
    if approved:
        old = apply_review(TEAM, old, "审核员", "approve", "旧批准", [], "2026-12-02T12:00:00Z")
    path = jobs.root / "reviews" / (package_id + ".json")
    path.parent.mkdir(exist_ok=True)
    jobs.save(path, old)
    return path


def test_bound_history_rechecks_each_decision_and_current_roles(rendered, monkeypatch):  # noqa: F811
    jobs, render = rendered
    package_id = make_package(jobs, render, monkeypatch, "代号Atom 新版本")
    jobs.set_team(PROJECT, TEAM, "老板")
    old = _legacy(jobs, package_id, approved=True)
    original = old.read_bytes()
    assert jobs.review_state(package_id)["state"] == "unbound"
    assert jobs.publish_blockers(package_id)
    with pytest.raises(AppError):
        jobs.review(package_id, "审核员", "approve", "")
    jobs.review(package_id, "小编", "submit", "")
    pending = jobs.package_review_context(PROJECT, package_id)["reviewToken"]
    jobs.review(package_id, "审核员", "reject", "请重提", expected=pending)
    jobs.review(package_id, "小编", "submit", "第二轮")
    with pytest.raises(AppError, match="已变化"):
        jobs.review(package_id, "审核员", "approve", "", expected=pending)
    jobs.review(package_id, "审核员", "approve", "")
    assert not jobs.publish_blockers(package_id)
    assert len(jobs.review_state(package_id)["legacyEvents"]) == 2
    assert old.read_bytes() == original
    jobs.set_team(
        PROJECT, {**TEAM, "members": [m for m in TEAM["members"] if m["name"] != "小编"]}, "老板"
    )
    assert "提交人" in jobs.publish_blockers(package_id)[0]
    jobs.set_team(PROJECT, TEAM, "老板")
    path = jobs.root / "reviews/v2" / (package_id + ".json")
    good = path.read_bytes()
    for key in (
        "projectId",
        "packageJobId",
        "archiveSha256",
        "packageReceiptSha256",
        "reject",
        "self",
        "duplicate",
        "corrupt",
        "nonfinite",
    ):
        envelope = json.loads(good)
        event = envelope["review"]["events"][-1]
        if key in envelope["binding"]:
            envelope["binding"][key] = "f" * len(envelope["binding"][key])
        elif key == "self":
            event.update(actor="小编", role="owner")
        elif key == "reject":
            event.update(action="reject", comment="实际驳回")
        del envelope["sha256"]
        envelope["sha256"] = fingerprint(envelope)
        raw = json.dumps(envelope).encode()
        if key == "duplicate":
            raw = raw.replace(b"{", b'{"sha256":"stale",', 1)
        if key == "corrupt":
            raw = raw[:-1]
        if key == "nonfinite":
            raw = raw.replace(b"{", b'{"x":NaN,', 1)
        path.write_bytes(raw)
        for action in (
            lambda: jobs.publish_blockers(package_id),
            lambda: jobs.review(package_id, "小编", "submit", ""),
        ):
            with pytest.raises(AppError) as error:
                action()
            assert error.value.code == "enterprise.review_invalid"
            assert path.read_bytes() == raw
    path.write_bytes(good)
    assert not jobs.publish_blockers(package_id)


@pytest.mark.browser
def test_real_studio_old_pending_must_be_resubmitted_and_reapproved(rendered, monkeypatch):  # noqa: F811
    jobs, render = rendered
    package_id = make_package(jobs, render, monkeypatch, "代号Atom 新版本")
    jobs.set_team(PROJECT, TEAM, "老板")
    old = _legacy(jobs, package_id, approved=False)
    original = old.read_bytes()
    pub_id = jobs.package(package_id)["publicationJobId"]
    from gamingcreator.ui import server

    async def runs(project):
        return {"runs": []}

    monkeypatch.setattr(server, "project_runs_payload", runs)
    pw = pytest.importorskip("playwright.sync_api")
    with workspace(jobs.repository) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_default_timeout(6500)
            page.goto(base + "/studio")
            page.evaluate(
                """async id => {
                const {lastPublicationJob} = await import("/assets/studio/publish_drafts.js");
                lastPublicationJob("artifacts/project", "", {kind:"publication",id});
            }""",
                pub_id,
            )
            page.get_by_role("tab", name="发布", exact=True).click()
            box = page.get_by_label("发布包审核", exact=True)
            box.locator("summary").first.click()
            pw.expect(box).to_contain_text("旧审核没有绑定项目")
            actor = box.get_by_role("combobox")
            actor.select_option("小编")
            with page.expect_response(
                lambda r: r.url.endswith("/api/enterprise/review") and r.request.method == "POST"
            ) as posted:
                box.get_by_role("button", name="提交审核", exact=True).click()
            assert posted.value.ok and len(posted.value.request.post_data_json["reviewToken"]) == 64
            pw.expect(box).to_contain_text("审核状态 · 审核中")
            actor.select_option("审核员")
            box.get_by_role("button", name="批准", exact=True).click()
            pw.expect(box).to_contain_text("审核状态 · 已通过")
            pw.expect(box).to_contain_text("不计入本次批准")
            assert old.read_bytes() == original
            assert not jobs.publish_blockers(package_id)
        finally:
            browser.close()
