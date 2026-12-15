"""A requested local ASR language is part of the content hash, never inferred from metadata."""

import asyncio
import json
import re

import pytest
from test_asr_words_cli import MODEL, FakeWords, _seed
from test_asr_words_jobs import _install_fake, post
from test_inspection_http import workspace

from gamingcreator.application.asr_word_timing import AsrSentenceFallback, AsrWord
from gamingcreator.domain.time import SourceRange
from gamingcreator.infrastructure.asr_words import (
    load_asr_words_projection,
    load_trusted_asr_words,
    transcribe_project_words,
)
from gamingcreator.infrastructure.asr_words_sidecar import valid_timings


class Recorder(FakeWords):
    def __init__(self, rows=None):
        super().__init__(rows)
        self.languages = []

    async def transcribe_words(self, request, context):
        self.languages.append(request.language)
        return await super().transcribe_words(request, context)


@pytest.mark.parametrize("mixed", [False, True])
def test_identical_text_does_not_cross_language_or_legacy_cache(tmp_path, mixed):
    repo, project, _ = _seed(tmp_path)
    rows = (AsrWord("media", SourceRange(0, 500000, 1000000), "Hello"),)
    if mixed:
        rows += (AsrSentenceFallback("media", SourceRange(500000, 1000000, 1000000), "原句"),)
    provider = Recorder(rows)

    def recognize(language):
        return asyncio.run(
            transcribe_project_words(
                project, "run-1", MODEL, repo, provider=provider, language=language
            )
        )

    legacy = recognize(None)
    old_path = legacy.result_directory / "words.json"
    original = old_path.read_bytes()
    assert json.loads(original)["schemaVersion"] == ("asr-words-v2" if mixed else "asr-words-v1")
    hashes = {legacy.result_hash}
    for language in ("en", "zh", "auto"):
        summary = recognize(language)
        assert summary.requested_language == language and not summary.reused
        assert summary.result_hash not in hashes
        hashes.add(summary.result_hash)
        reused = recognize(language)
        assert reused.reused and reused.result_hash == summary.result_hash
        assert reused.to_json()["requestedLanguage"] == language
        document = json.loads((summary.result_directory / "words.json").read_bytes())
        assert document["schemaVersion"] == "asr-words-v3"
        assert document["requestedLanguage"] == language
        for invalid in ("jp", "", True, None, []):
            assert not valid_timings({**document, "requestedLanguage": invalid}, 1000000)
        assert not valid_timings({**document, "schemaVersion": "asr-words-v2"}, 1000000)
        projected = asyncio.run(load_asr_words_projection(project, "run-1", summary.result_hash))
        assert projected["requestedLanguage"] == language
        assert projected["schemaVersion"] == "asr-words-http-v3"
        assert (
            asyncio.run(load_trusted_asr_words(project, "run-1", summary.result_hash, strict=True))
            == rows
        )
    assert recognize(None).result_hash == legacy.result_hash
    assert provider.languages == ["zh", "en", "zh", "auto"]
    assert old_path.read_bytes() == original


def test_http_bad_language_refused_before_provider_or_task(tmp_path, monkeypatch):
    repo, project, _ = _seed(tmp_path)
    provider = _install_fake(monkeypatch)
    with workspace(repo) as base:
        for value in ["", "fr", "中文", 1, None, [], True]:
            body = {"projectId": "project", "runId": "run-1", "model": MODEL, "language": value}
            status, _, response = post(base, "/api/asr-words", body)
            assert status == 400 and json.loads(response)["code"] == "asr.task_input"
    assert not provider.calls
    assert not (project / "runs/run-1/asr-words").exists()


@pytest.mark.browser
def test_studio_language_selection_separates_hashes_and_reports_reuse(tmp_path, monkeypatch):
    from gamingcreator.ui import server

    pw = pytest.importorskip("playwright.sync_api")
    repo, _, _ = _seed(tmp_path)
    provider = _install_fake(monkeypatch, Recorder())
    monkeypatch.setattr(
        server, "discover_projects", lambda root: [{"path": "project", "name": "project"}]
    )
    with workspace(repo) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        try:
            page = browser.new_page()
            page.set_default_timeout(5000)
            page.goto(base + "/studio")
            page.get_by_role("tab", name="剪辑", exact=True).click()
            page.get_by_role("tab", name="导出", exact=True).click()
            page.locator(".subtitle-choice").select_option("burn")
            enabled = page.get_by_label("逐词高亮预览", exact=True)
            enabled.check()
            page.get_by_label("词级结果任务").fill("run-1")
            lang = page.get_by_label("识别语种", exact=True)
            hash_field = page.get_by_label("词级结果校对码")
            hashes = []
            for code, name in [("en", "英文"), ("auto", "自动识别"), ("en", "英文")]:
                lang.select_option(code)
                pw.expect(hash_field).to_have_value("")
                with page.expect_response(
                    lambda r: r.url.endswith("/api/asr-words") and r.request.method == "POST"
                ) as sent:
                    page.get_by_role("button", name="开始本机识别").click()
                assert sent.value.request.post_data_json["language"] == code
                assert sent.value.json()["requestedLanguage"] == code
                pw.expect(hash_field).to_have_value(re.compile("^[0-9a-f]{64}$"))
                pw.expect(page.get_by_text("识别完成（请求：" + name, exact=False)).to_be_visible()
                hashes.append(hash_field.input_value())
            assert hashes[0] != hashes[1] and hashes[0] == hashes[2]
            assert provider.languages == ["en", "auto"]
            pw.expect(page.get_by_text("复用已核对结果", exact=False)).to_be_visible()
            enabled.uncheck()
            enabled.check()
            pw.expect(lang).to_have_value("en")
            pw.expect(hash_field).to_have_value(hashes[-1])
        finally:
            browser.close()
