"""The server names the ZIP; if that header is absent use a meaningful fallback."""

import hashlib
from zipfile import ZipFile

import pytest
from test_inspection_http import get, workspace

from gamingcreator.ui.creation_jobs import CreationJobs
from gamingcreator.ui.package_jobs import PackageResource
from gamingcreator.ui.server import InspectionHandler

pw = pytest.importorskip("playwright.sync_api")
pytestmark = pytest.mark.browser
PKG = "b" * 32
URL = f"/api/creation/jobs/{PKG}/package-files/package.zip?download=1"


def _mount_batch(page, base):
    batch = {
        "batchId": "c" * 32,
        "status": "completed",
        "profile": {"Platform": "bilibili"},
        "items": [
            {
                "status": "completed",
                "planId": "ad-evidence-hook",
                "subtitleStyle": "standard",
                "stages": {"package": {"status": "completed", "jobId": PKG}},
            }
        ],
    }
    page.route(
        "**/api/creation/ad-batches?*", lambda route: route.fulfill(json={"batches": [batch]})
    )
    page.route(
        "**/api/creation/ad-batch-revisions?*", lambda route: route.fulfill(json={"revisions": []})
    )
    page.goto(base + "/studio")
    page.evaluate("""async () => {
        const {h,render} = await import('/assets/vendor/preact.module.js');
        const {AdBatches} = await import('/assets/studio/ad_batches.js');
        const mount = document.createElement("div");
        document.body.append(mount);
        render(h(AdBatches, {project:"artifacts/project", planJob:{jobId:"a".repeat(32),
            resultReceiptSha256:"d".repeat(64), plans:[{id:"ad-evidence-hook",ready:true}],
            brief:{platforms:["bilibili"]}}, onChanged(){}}), mount);
    }""")
    anchor = page.get_by_role("link", name="下载 ZIP", exact=True)
    pw.expect(anchor).to_have_attribute("href", URL)
    pw.expect(anchor).to_have_attribute("download", "package.zip")
    return anchor


def test_server_filename_and_headerless_fallback_have_identical_bytes(tmp_path, monkeypatch):
    archive = tmp_path / "fixture.zip"
    with ZipFile(archive, "w") as zipped:
        zipped.writestr("synthetic.txt", "synthetic local package")
    expected = hashlib.sha256(archive.read_bytes()).hexdigest()
    filename = "合成广告 - 本机.zip"

    def package_file(self, job_id, name):
        assert job_id == PKG and name == "package.zip"
        return PackageResource(archive, expected, "application/zip", filename)

    monkeypatch.setattr(CreationJobs, "package_file", package_file)
    serve = InspectionHandler._serve_media

    def without_disposition(self, resource, download=False, filename="creation.mp4"):
        return serve(
            self, resource, False if isinstance(resource, PackageResource) else download, filename
        )

    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(accept_downloads=True)
            link = _mount_batch(page, base)
            for proposed in (filename, "package.zip"):
                if proposed == filename:
                    assert (
                        "filename*=UTF-8" in get(base, URL, method="HEAD")[1]["Content-Disposition"]
                    )
                else:
                    monkeypatch.setattr(InspectionHandler, "_serve_media", without_disposition)
                    assert "Content-Disposition" not in get(base, URL, method="HEAD")[1]
                with page.expect_download() as accepted:
                    link.click()
                obj = accepted.value
                assert obj.suggested_filename == proposed
                assert hashlib.sha256(obj.path().read_bytes()).hexdigest() == expected
        finally:
            browser.close()
