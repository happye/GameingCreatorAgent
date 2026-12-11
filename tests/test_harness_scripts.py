"""Harness helpers: affected-test selection, status numbers, basetemp reclaim allow-list."""

import importlib.util
import json
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


affected = _load("affected_tests", ROOT / "scripts/affected_tests.py")
status = _load("status_script", ROOT / "scripts/status.py")
harness_conftest = _load("harness_conftest", ROOT / "tests/conftest.py")


def test_changed_test_file_selects_itself():
    tests, full, _ = affected.select(["tests/test_harness_scripts.py"])
    assert (tests, full) == (["tests/test_harness_scripts.py"], False)


def test_changed_module_selects_its_importers_only():
    tests, full, ui = affected.select(["src/gamingcreator/application/retrieval.py"])
    assert not full and not ui
    assert "tests/test_retrieval_action_aliases.py" in tests
    deep, _, _ = affected.select(["src/gamingcreator/application/retrieval.py"], deep=True)
    assert set(tests) < set(deep)


def test_config_change_selects_full_suite_and_docs_select_nothing():
    assert affected.select(["pyproject.toml"])[1] is True
    assert affected.select(["docs/references/testing-guide.md"]) == ([], False, False)


def test_unnamed_static_ui_file_selects_browser_tests():
    tests, _, ui = affected.select(["src/gamingcreator/ui/static/style.css"])
    assert ui and tests
    assert all("playwright" in (ROOT / t).read_text(encoding="utf-8") for t in tests)


def test_board_drift_detects_changed_scope_even_at_same_total(tmp_path, monkeypatch):
    catalog = json.loads((ROOT / "feature_list.json").read_text(encoding="utf-8"))
    card = next(row for row in catalog["product_features"] if row.get("scope_change") == "revised")
    card["acceptance"] += "（验收条件已更新）"
    (tmp_path / "feature_list.json").write_text(json.dumps(catalog), encoding="utf-8")
    board = Path("docs/progress/data.js")
    (tmp_path / board).parent.mkdir(parents=True)
    (tmp_path / board).write_bytes((ROOT / board).read_bytes())
    monkeypatch.setattr(status, "ROOT", tmp_path)
    assert card["id"] in status.board_drift(status.feature_counts())[0]


def test_dashboard_filters_catalog_and_links_batches():
    pw = pytest.importorskip("playwright.sync_api")
    catalog = json.loads((ROOT / "feature_list.json").read_text(encoding="utf-8"))
    rows = catalog["product_features"]
    with pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto((ROOT / "docs/progress/index.html").as_uri())
        cards = page.locator("[data-f]")
        pw.expect(cards).to_have_count(len(rows))
        pw.expect(page.locator("#feature-link")).to_contain_text(str(len(rows)))
        for change in ("added", "revised"):
            page.locator(f'#fseg [data-v="{change}"]').click()
            expected = {r["id"] for r in rows if r.get("scope_change") == change}
            assert set(cards.evaluate_all("els => els.map(e=>e.dataset.f)")) == expected
        page.locator("#fq").fill("P020")
        page.locator('[data-batch="3"]').click()
        pw.expect(page.locator("#batch")).to_have_value("3")
        pw.expect(page.locator("#fq")).to_have_value("")
        page.locator('#fseg [data-v="added"]').click()
        expected = {
            r["id"] for r in rows if "3" in r["batches"] and r.get("scope_change") == "added"
        }
        assert set(cards.evaluate_all("els => els.map(e=>e.dataset.f)")) == expected
        page.locator('[data-f="P054"]').click()
        pw.expect(page.locator("#dbody")).to_contain_text("验收条件")
        pw.expect(page.locator("#dbody")).to_contain_text("还没有方案")
        browser.close()


def test_status_counts_match_sources():
    counts = status.feature_counts()
    data = json.loads((ROOT / "feature_list.json").read_text(encoding="utf-8"))
    assert counts["planned"] == len(data["product_features"])
    assert sum(status.tech_debt_counts().values()) > 0
    assert status.board_drift(counts) == []
    assert {j["id"] for j in status.journeys()} >= {"J1", "J2", "J3"}


@pytest.mark.parametrize(
    ("relative", "allowed"),
    [
        ("pytest-tmp-run", True),
        ("pt-run", True),
        ("pytest-runs/abc/tmp", True),
        ("pytest-runs", False),
        ("pytest-runs/abc", False),
        ("scratch", False),
        ("models", False),
        ("a/models/b", False),
        (".", False),
    ],
)
def test_reclaim_allow_list(tmp_path, relative, allowed):
    cache = tmp_path / ".cache"
    assert harness_conftest._reclaimable_basetemp(cache / relative, cache) is allowed


def test_status_check_flags_a_handoff_older_than_status():
    import importlib.util

    spec = importlib.util.spec_from_file_location("status_script", ROOT / "scripts/status.py")
    status = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(status)
    fresh = "## 最近一次会话（2026-11-04，Codex）"
    assert status.handoff_problems("完成（2026-11-03）", fresh) == []
    assert status.handoff_problems("完成（2026-11-05）", fresh)
    assert status.handoff_problems("完成（2026-11-03）", "# HANDOFF")
