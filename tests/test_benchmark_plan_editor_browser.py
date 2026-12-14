"""Source/query form workflows with explicit unknowns and no source reads."""

import json
from pathlib import Path

import pytest

from gamingcreator.application.benchmark_plan_draft import decode_draft, draft_to_plan, empty_draft
from gamingcreator.application.benchmark_preparation import loads_plan
from gamingcreator.ui.benchmark_plan_editor import render_plan_editor


@pytest.mark.parametrize("width", [1366, 390])
def test_plan_form_unknown_save_reload_binding_protection_and_existing_plan_export(tmp_path, width):
    playwright = pytest.importorskip("playwright.sync_api")
    path = tmp_path / "登记 中文.html"
    path.write_text(render_plan_editor(empty_draft()), encoding="utf-8")
    with playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": width, "height": 900}, accept_downloads=True)
            foreign, errors = [], []
            page.on(
                "request",
                lambda request: (
                    foreign.append(request.url)
                    if not request.url.startswith(("file:", "data:", "blob:"))
                    else None
                ),
            )
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(path.as_uri())

            def download(selector):
                with page.expect_download() as pending:
                    page.locator(selector).click()
                return Path(pending.value.path()).read_bytes()

            assert decode_draft(download("#save-draft")) == empty_draft()
            page.locator("#dataset-id").fill("程序表单示例，不是真实人评")
            for index in range(2):
                page.locator("#add-source").click()
                row = page.locator(".source-row").nth(index)
                row.locator("[data-field='path']").fill(f"G:/fixture/录像 {index}.mp4")
                row.locator("[data-field='partition']").select_option("development")
                if index:
                    row.locator("[data-field='modelResultsViewed']").select_option("yes")
                page.locator("#add-query").click()
                query = page.locator(".query-row").nth(index)
                query.locator("[data-field='text']").fill(f"事前需求{index}")
                query.locator("[data-field='family']").fill(f"需求归组{index}")
                query.locator("[data-field='kind']").select_option(
                    "main" if index == 0 else "negative"
                )
                query.locator("[data-field='sourceId']").select_option(f"source-{index + 1}")
            partial = download("#save-draft")
            assert decode_draft(partial)["sources"][0]["modelResultsViewed"] is None
            page.locator("#export-plan").click()
            playwright.expect(page.locator("#status")).to_contain_text("明确选择")
            source = page.locator(".source-row").first
            source.locator("[data-field='modelResultsViewed']").select_option("no")
            source.locator("[data-field='id']").fill("clip-1")
            playwright.expect(
                page.locator(".query-row").first.locator("[data-field='sourceId']")
            ).to_have_value("clip-1")
            source.locator("button").click()
            playwright.expect(page.locator("#status")).to_contain_text("还有关联查询")
            playwright.expect(page.locator(".source-row")).to_have_count(2)
            complete = download("#save-draft")
            plan_data = download("#export-plan")
            plan = loads_plan(plan_data.decode())
            assert plan.document == draft_to_plan(decode_draft(complete)).document
            assert plan.document["humanReferences"]["confirmed"] is False
            assert all(not query["referenceEvents"] for query in plan.document["queries"])
            upload = {"name": "partial.json", "mimeType": "application/json", "buffer": partial}
            page.once("dialog", lambda dialog: dialog.dismiss())
            page.locator("#load-draft").set_input_files(upload)
            playwright.expect(page.locator("#status")).to_contain_text("取消载入")
            assert download("#save-draft") == complete
            playwright.expect(page.locator("#load-draft")).to_have_value("")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#load-draft").set_input_files(upload)
            playwright.expect(page.locator("#status")).to_contain_text("草稿已载入")
            playwright.expect(
                page.locator(".source-row").first.locator("[data-field='modelResultsViewed']")
            ).to_have_value("")
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#load-draft").set_input_files(
                {"name": "complete.json", "mimeType": "application/json", "buffer": complete}
            )
            playwright.expect(
                page.locator(".source-row").first.locator("[data-field='id']")
            ).to_have_value("clip-1")
            invalid = b'{"datasetId":"a","datasetId":"b","sources":[],"queries":[],"schemaVersion":"benchmark-plan-draft-v1"}'
            page.locator("#load-draft").set_input_files(
                {"name": "duplicate.json", "mimeType": "application/json", "buffer": invalid}
            )
            playwright.expect(page.locator("#status")).to_contain_text("重复字段")
            playwright.expect(page.locator(".source-row")).to_have_count(2)
            page.evaluate("""() => {
                const original = File.prototype.text;
                File.prototype.text = function() {
                    if (this.name !== 'late.json') return original.call(this);
                    return new Promise(resolve => { window.finishPlanLoad = () => original.call(this).then(resolve); });
                };
            }""")
            page.locator("#load-draft").set_input_files(
                {"name": "late.json", "mimeType": "application/json", "buffer": complete}
            )
            page.locator("#dataset-id").fill("保留当前新编辑")
            page.evaluate("() => window.finishPlanLoad()")
            playwright.expect(page.locator("#status")).to_contain_text("保留当前编辑")
            playwright.expect(page.locator("#dataset-id")).to_have_value("保留当前新编辑")
            assert page.evaluate("() => document.documentElement.scrollWidth <= innerWidth")
            assert not foreign and not errors
            assert json.loads(plan_data)["labelVersion"] is None
        finally:
            browser.close()


def test_renaming_a_source_through_another_sources_id_keeps_each_query(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    path = tmp_path / "登记.html"
    path.write_text(render_plan_editor(empty_draft()), encoding="utf-8")
    with playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1366, "height": 900}, accept_downloads=True)
            page.goto(path.as_uri())
            for index in range(2):
                page.locator("#add-source").click()
                page.locator("#add-query").click()
                page.locator(".query-row").nth(index).locator(
                    "[data-field='sourceId']"
                ).select_option(f"source-{index + 1}")
            # "source-2" -> "source-" -> "source-1" (briefly the other row's ID) -> "source-11"
            renamed = page.locator(".source-row").nth(1).locator("[data-field='id']")
            renamed.click()
            renamed.press("End")
            renamed.press("Backspace")
            renamed.press_sequentially("11")
            with page.expect_download() as pending:
                page.locator("#save-draft").click()
            draft = decode_draft(Path(pending.value.path()).read_bytes())
            assert [query["sourceId"] for query in draft["queries"]] == ["source-1", "source-11"]
        finally:
            browser.close()


def test_changed_source_path_invalidates_only_its_declarations_and_query_links(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    draft = empty_draft()
    draft["datasetId"] = "合成样例，不是真人登记"
    draft["sources"] = [
        {
            "id": letter,
            "path": f"G:/fixture/{letter}.mp4",
            "recordingGroup": letter,
            "partition": "test",
            "modelResultsViewed": False,
        }
        for letter in "AB"
    ]
    draft["queries"] = [
        {
            "id": f"q{letter}",
            "sourceId": letter,
            "text": f"查询 {letter}",
            "family": letter,
            "kind": "main",
        }
        for letter in "AB"
    ]
    evidence = {
        "schemaVersion": "benchmark-plan-evidence-v1",
        "sources": {f"G:/fixture/{letter}.mp4": {"notes": [f"证据 {letter}"]} for letter in "ABC"},
    }
    path = tmp_path / "plan.html"
    path.write_text(render_plan_editor(draft, evidence), encoding="utf-8")
    with playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(path.as_uri())
        first = page.locator(".source-row").first
        path_input = first.locator("[data-field=path]")
        path_input.dispatch_event("input")
        assert first.locator("[data-field=modelResultsViewed]").input_value() == "no"
        assert first.locator(".evidence").inner_text().endswith("证据 A")
        # Loading an equivalent JSON with a different property order needs no overwrite.
        page.locator("#load-draft").set_input_files(
            {
                "name": "same.json",
                "mimeType": "application/json",
                "buffer": json.dumps(draft).encode(),
            }
        )
        playwright.expect(page.locator("#status")).to_contain_text("已载入")
        first.locator("[data-field=id]").fill("renamed")
        path_input.fill("G:/fixture/C.mp4")
        assert first.locator(".evidence").inner_text().endswith("证据 C")
        assert "证据 A" not in first.inner_text()
        for field in ("recordingGroup", "partition", "modelResultsViewed"):
            assert first.locator(f"[data-field={field}]").input_value() == ""
        assert page.locator(".query-row [data-field=sourceId]").first.input_value() == ""
        page.locator("#export-plan").click()
        playwright.expect(page.locator("#status")).to_contain_text("明确选择")
        with page.expect_download() as pending:
            page.locator("#save-draft").click()
        saved = decode_draft(Path(pending.value.path()).read_bytes())
        assert saved["sources"][0] == {
            "id": "renamed",
            "path": "G:/fixture/C.mp4",
            "recordingGroup": None,
            "partition": "",
            "modelResultsViewed": None,
        }
        assert saved["queries"][0] == {**draft["queries"][0], "sourceId": ""}
        for key in ("sources", "queries"):
            assert saved[key][1] == draft[key][1]
        browser.close()
