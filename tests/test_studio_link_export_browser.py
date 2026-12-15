"""A slow shared link must never expose a disposable previous editor."""

import json
from urllib.parse import urlencode

import pytest
from test_creation_jobs import finish, service  # noqa: F401
from test_creation_revision_jobs import payload, revisions  # noqa: F401
from test_inspection_http import workspace


@pytest.mark.parametrize("cancel_link", [False, True], ids=["open", "cancel"])
def test_revision_link_cannot_reset_subtitles_or_replace_the_selected_source(
    revisions,  # noqa: F811
    cancel_link,
):
    playwright = pytest.importorskip("playwright.sync_api")
    jobs, parent, _ = revisions
    revision = jobs.submit("revision", payload(jobs, parent))["jobId"]
    assert finish(jobs, revision)["status"] == "completed"
    project = "artifacts/project"
    last = json.dumps({project: {"id": parent, "kind": "plan"}})
    href = "/studio?" + urlencode({"project": project, "job": revision})
    with workspace(jobs.repository) as base, playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            expect = playwright.expect
            # This fixture has no source files; do not ask its in-memory store for thumbnails.
            page.route("**/api/media?*", lambda route: route.fulfill(status=404))
            page.add_init_script(f"localStorage.setItem('studio-last-job-v1', {last!r})")
            lookup = "**/api/creation/jobs/" + revision
            pending = []
            page.route(lookup, lambda route: pending.append(route), times=1)
            with page.expect_request(lookup):
                page.goto(base + href)
            page.get_by_role("tab", name="发布", exact=True).click()
            expect(page.get_by_role("button", name="改为恢复上次发布页")).to_be_visible()
            expect(page.get_by_label("成片列表", exact=True)).to_have_count(0)
            expect(page.get_by_label("发布信息", exact=True)).to_have_count(0)
            page.get_by_role("tab", name="剪辑", exact=True).click()
            cancel = page.get_by_role("button", name="改为恢复上次剪辑")
            export = page.get_by_role("tab", name="导出", exact=True)
            choice = page.locator("select.subtitle-choice")
            expect(cancel).to_be_visible()
            expect(choice).to_have_count(0)
            expect(page.locator(".export-movie")).to_have_count(0)
            if cancel_link:
                cancel.click()
                assert "job=" not in page.url
                expect(page.get_by_text("方案原样", exact=True)).to_be_visible()
                export.click()
                choice.select_option("sidecar")
            with page.expect_response(lookup):
                pending.pop().continue_()
            expected = "方案原样" if cancel_link else "已保存的版本"
            expect(page.get_by_text(expected, exact=True)).to_be_visible()
            export.click()
            if not cancel_link:
                choice.select_option("sidecar")
            with page.expect_request("**/api/creation/renders") as request:
                page.locator(".export-movie").click()
            body = request.value.post_data_json
            assert body["subtitleMode"] == "sidecar"
            if cancel_link:
                assert body["planJobId"] == parent and "revisionJobId" not in body
            else:
                assert body["revisionJobId"] == revision and "planJobId" not in body
        finally:
            browser.close()
