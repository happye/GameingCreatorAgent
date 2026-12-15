# Testing guide

Use [AGENTS.md §Testing](../../AGENTS.md#testing) for authorization, including after resuming a session. Record results with the change. Choose one check that distinguishes the intended outcome from the defect, then expand only for affected behavior.

## Choose a check

| Need | Action |
| --- | --- |
| Docs or instructions | Check affected links, examples and constraints. For status or dashboard changes use `python -B scripts/status.py --check` after `. ./scripts/env.ps1` |
| Known behavior | `./scripts/quiet.ps1 pytest tests/test_x.py::test_y` with the actual node or file |
| Multiple affected paths | Preview with `./scripts/test-affected.ps1 -Base <ref> -ListOnly` and use explicit nodes or `./scripts/quiet.ps1 test-affected -Base <ref>` |
| Explicitly requested full run | `./scripts/quiet.ps1 verify`. An explicitly requested release check uses `./scripts/quiet.ps1 verify -Release` and adds reproducible wheel builds. Distribution requires a passing release check |

`test-affected.ps1` diffs against `HEAD` (pass `-Base <ref>` for a branch) and selects:
- changed test files;
- tests that import a changed module (`-Deep` adds tests of the modules that import it);
- tests that name a changed script or static UI file. A UI file nobody names selects every browser test.

The diff includes unrelated local changes and untracked files. Changes to `tests/conftest.py`, `pyproject.toml` or `uv.lock` select the entire suite before marker filtering. If the selection says FULL or spans unrelated browser tests, pick explicit nodes for the actual risk. An empty selection or a filtered-out run proves nothing about the changed behavior.

## Markers

`tests/conftest.py` applies these automatically from each module's source, so nobody tags tests by hand:
- `browser`: imports Playwright or `importorskip`s it.
- `local_data`: reads real dated `artifacts/<name>-YYYYMMDD` folders or `GameVideos/` and skips when absent.
- `ffmpeg`: mentions ffmpeg/ffprobe.
- `media`: the explicit project-FFmpeg integration marker.

Affected selection uses `-m "not browser and not local_data"` unless UI files changed or `-Browser` is given. Pick relevant footage tests explicitly for acceptance evidence.

## Rules

- For a documented, known defect use `@pytest.mark.xfail(strict=False, reason="TDxxx")` and a tech-debt row. Remove the marker with the fix. Diagnose a new failure before considering isolation.
- Use `./scripts/quiet.ps1 retry .cache/test-logs/<run>-failed.txt` with the actual path from the summary. The file contains complete IDs, including spaces. Keep large parameter values out of node names with `pytest.param(..., id="short-name")` on Windows. If no usable file exists, select the failing function from the failure excerpt.
- Keep the original filename. For `verify-*-failed.txt`, retry preserves `-W error` and uses a separate cache. This checks only the listed nodes. Reproduce any other relevant environment or custom options separately before closing the repair.
- Ordinary `quiet.ps1 pytest` disables the cache provider. Full verification uses a per-run cache. Only use `--lf --last-failed-no-failures=none` with pytest's cache provider enabled and the original failure cache. Never infer it from an unrelated run.
- Do not create new `.cache/<name>` basetemp or JUnit folders per run. `verify.ps1` deletes its run folder when the run passes; a failing run keeps its folder and prints the path, and leftovers older than a day are pruned. Set `GC_KEEP_TEST_MEDIA=1` to keep media.
- Tests assert behavior: inputs, source-time bounds, persistence, errors. A passing compile is not feature evidence; attach test evidence to the feature's sprint or commit.

## Browser setup (once per machine)

```powershell
. ./scripts/env.ps1
./.tools/uv/uv.exe --no-config sync --locked --extra asr --extra retrieval --extra ui-test --python ./.venv/Scripts/python.exe --no-python-downloads
./.venv/Scripts/python.exe -B -m playwright install chromium
```

## Retrieval benchmark

The quality gate is in [phase-0-benchmark](phase-0-benchmark.md). Top-10 Useful Rate always uses ten slots; missing and duplicate events score zero; independent human-judged usable events must reach ≥70%. Main, sparse-positive and negative queries are frozen before results are viewed. Keep raw footage outside Git.

[October 2026 test records](../archive/history/testing-guide-2026-10.md) are for historical reference only.
