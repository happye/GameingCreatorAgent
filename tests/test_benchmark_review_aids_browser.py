"""Step-7 scoring aids: the live tally must agree with step-8 scoring; nothing is pre-filled."""

import asyncio
import json
from pathlib import Path

import pytest
from test_benchmark_review import build, review_fixture

from gamingcreator.application.benchmark import parse_manifest, run_benchmark
from gamingcreator.application.benchmark_review import judged_manifest, validate_review
from gamingcreator.ui.benchmark_review import render_benchmark_review

# (slot, grade, human event) as a reviewer might fill them; slot 2 is a known duplicate.
LABELS = (
    (1, "2", "human-0"),
    (3, "3", "human-0"),  # same independent event as slot 1: a duplicate at step 8
    (4, "1", ""),
    (5, "2", "human-4"),
    (6, "0", ""),
    (7, "3", "human-5"),
)


@pytest.mark.parametrize("width", [1366, 390])
def test_live_tally_matches_step_eight_scoring_and_never_prefills(tmp_path, width):
    playwright = pytest.importorskip("playwright.sync_api")
    fixture = review_fixture(tmp_path, 11)
    raw = fixture[0]
    # One frozen reference overlaps every candidate interval (100-800 ms) in time.
    raw["queries"][0]["referenceEvents"][3]["usableRanges"] = [
        {"startUs": 500_000, "endUs": 900_000}
    ]
    context, template = build(fixture)
    path = tmp_path / "review.html"
    path.write_text(render_benchmark_review(context, template), encoding="utf-8")
    with playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": width, "height": 900}, accept_downloads=True)
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.goto(path.as_uri())
            tally = page.locator("[data-tally]").first
            playwright.expect(tally).to_contain_text("评为可用的不同独立事件 0 个")
            # No pass threshold while grading: the count must not steer judgments.
            for word in ("门槛", "还差", "已够", "7 个"):
                playwright.expect(tally).not_to_contain_text(word)
            # Overlap notes name the reference but never fill anything in.
            playwright.expect(page.locator(".overlap").first).to_contain_text("human-3")
            assert all(
                value == ""
                for value in page.locator('[data-field="grade"]').evaluate_all(
                    "nodes => nodes.map(node => node.value)"
                )
            )
            assert page.locator(".reference-replay").count() == 10
            # Without a verified clock, reference replays stay disabled and say why.
            assert all(
                page.locator(".reference-replay").evaluate_all(
                    "nodes => nodes.map(node => node.disabled)"
                )
            )
            playwright.expect(page.locator('[data-clock="reference-note"]').first).not_to_be_empty()
            page.locator("#recordedOn").fill("2026-10-27")
            page.locator("#reviewer").fill("synthetic-browser-only")
            page.locator("#reviewed").check()
            for slot, grade, human in LABELS:
                card = page.locator(f'.slot[data-slot="{slot}"]')
                card.locator('[data-field="grade"]').select_option(grade)
                card.locator('[data-field="humanEventId"]').select_option(human)
                card.locator('[data-field="reason"]').fill("Synthetic judgment, never real.")
            playwright.expect(page.locator("#reviewed")).not_to_be_checked()
            page.locator("#reviewed").check()
            warning = page.locator('.slot[data-slot="3"] .slot-warning')
            playwright.expect(warning).to_be_visible()
            playwright.expect(warning).to_contain_text("第1位")
            playwright.expect(warning).not_to_contain_text("0分")
            shown = tally.evaluate("node => ({...node.dataset})")
            with page.expect_download() as pending:
                page.locator("#download-record").click()
            saved = Path(pending.value.path()).read_bytes()
            record = validate_review(saved, template, context)
            # J/K walk the scorable positions; the known duplicate slot 2 is skipped.
            page.locator('.slot[data-slot="1"] [data-field="grade"]').focus()
            page.keyboard.press("k")
            focused = page.evaluate("() => document.activeElement.closest('.slot').dataset.slot")
            assert focused == "3"
            page.keyboard.press("j")
            assert (
                page.evaluate("() => document.activeElement.closest('.slot').dataset.slot") == "1"
            )
            # The event drop-down keeps its type-ahead; P replays (no clock here: a reason).
            page.locator('.slot[data-slot="1"] [data-field="humanEventId"]').focus()
            page.keyboard.press("k")
            assert page.evaluate("() => document.activeElement.dataset.field") == "humanEventId"
            initial = page.locator("#play-state").inner_text()
            page.locator('.slot[data-slot="1"] [data-field="grade"]').focus()
            page.keyboard.press("p")
            playwright.expect(page.locator("#play-state")).not_to_have_text(initial)
            playwright.expect(page.locator("#play-state")).to_contain_text("原片")
            # An explicit record import must not silently overwrite an unfinished draft.
            page.locator("#save-draft").click()
            page.locator("textarea").first.fill("导入前的本机草稿")
            playwright.expect(page.locator("#reviewed")).not_to_be_checked()
            # This form cannot validate yet, but cancellation must preserve the partial edit.
            page.locator("#recordedOn").fill("")
            previous = page.evaluate("localStorage.getItem(localStorage.key(0))")
            upload = {"name": "saved.json", "mimeType": "application/json", "buffer": saved}
            page.once("dialog", lambda dialog: dialog.dismiss())
            page.locator("#load-record").set_input_files(upload)
            playwright.expect(page.locator("#status")).to_contain_text("取消载入")
            playwright.expect(page.locator("textarea").first).to_have_value("导入前的本机草稿")
            playwright.expect(page.locator("#recordedOn")).to_have_value("")
            playwright.expect(page.locator("#load-record")).to_have_value("")
            assert page.evaluate("localStorage.getItem(localStorage.key(0))") == previous
            # Reloading the exact same file restores only its own recorded status and counts.
            page.once("dialog", lambda dialog: dialog.accept())
            page.locator("#load-record").set_input_files(upload)
            playwright.expect(page.locator("#reviewed")).to_be_checked()
            playwright.expect(page.locator("#status")).to_contain_text("已载入")
            playwright.expect(page.locator("#draft-note")).to_contain_text("已暂停自动保存")
            assert page.evaluate("localStorage.getItem(localStorage.key(0))") == previous
            assert tally.evaluate("node => ({...node.dataset})") == shown
            # Typing in the reason box never moves between positions.
            page.locator('.slot[data-slot="1"] [data-field="reason"]').press("k")
            assert (
                page.evaluate("() => document.activeElement.closest('.slot').dataset.slot") == "1"
            )
            playwright.expect(page.locator("#reviewed")).not_to_be_checked()
            with page.expect_download() as changed:
                page.locator("#download-record").click()
            revised = validate_review(Path(changed.value.path()).read_bytes(), template, context)
            assert not revised["reviewed"]
            assert not errors
        finally:
            browser.close()
    hits = fixture[-1]

    async def search(query):
        return hits

    async def verify(media):
        return None

    report = asyncio.run(
        run_benchmark(parse_manifest(judged_manifest(context, record)), search, verify_media=verify)
    )
    scored = report["queries"][0]
    useful = {row["humanEventId"] for row in scored["slots"] if row["useful"] is True}
    assert int(shown["useful"]) == len(useful) == 3
    assert int(shown["duplicates"]) == scored["duplicateSlots"] == 2
    assert int(shown["unjudged"]) == scored["unjudgedSlots"] == 3
    assert int(shown["missing"]) == scored["missingSlots"] == 0
    assert json.loads(json.dumps(record))["queries"][0]["slots"][1]["grade"] is None


def test_draft_resume_and_pending_fields_do_not_sign_off_or_cross_attempts(tmp_path):
    playwright = pytest.importorskip("playwright.sync_api")
    context, template = build(review_fixture(tmp_path, 3))
    path = tmp_path / "review.html"
    original = render_benchmark_review(context, template)
    path.write_text(original, encoding="utf-8")
    with playwright.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page(viewport={"width": 390, "height": 844})
        page.goto(path.as_uri())
        expect = playwright.expect
        one = page.locator('.slot[data-slot="1"]').first
        three = page.locator('.slot[data-slot="3"]').first
        grade = one.locator('[data-field="grade"]')
        grade.select_option("2")
        assert page.evaluate("localStorage.length") == 0
        page.locator("#save-draft").click()
        page.locator("#reviewer").fill("测试人")
        page.locator("#reviewed").check()
        one.locator("textarea").fill("尚未选择独立事件")
        page.reload()
        expect(grade).to_have_value("")
        page.locator("#resume-draft").click()
        expect(grade).to_have_value("2")
        expect(one.locator("textarea")).to_have_value("尚未选择独立事件")
        expect(page.locator("#reviewer")).to_have_value("测试人")
        expect(page.locator("#reviewed")).not_to_be_checked()
        page.locator("#download-record").click()
        expect(page.locator("#status")).to_contain_text("日期")
        jump = page.locator("#next-pending")
        jump.click()
        event = one.locator('[data-field="humanEventId"]')
        expect(event).to_be_focused()
        event.select_option("human-0")
        jump.click()
        expect(three.locator('[data-field="grade"]')).to_be_focused()
        three.locator('[data-field="grade"]').select_option("0")
        jump.click()
        expect(three.locator("textarea")).to_be_focused()
        three.locator("textarea").fill("无关")
        expect(jump).to_be_disabled()
        expect(page.locator("#review-progress")).to_have_text("已填齐 2 / 2 位")
        other = render_benchmark_review(context, {**template, "basisSha256": "0" * 64})
        path.write_text(other, encoding="utf-8")
        page.reload()
        expect(page.locator("#resume-draft")).to_be_hidden()
        expect(grade).to_have_value("")
        path.write_text(original, encoding="utf-8")
        page.reload()
        page.locator("#resume-draft").click()
        expect(jump).to_be_disabled()
        page.once("dialog", lambda dialog: dialog.accept())
        page.locator("#clear-draft").click()
        expect(grade).to_have_value("2")
        page.reload()
        expect(grade).to_have_value("")
        expect(page.locator("#resume-draft")).to_be_hidden()
        browser.close()
