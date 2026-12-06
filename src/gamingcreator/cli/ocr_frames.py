"""CLI output for the local on-screen text report."""

import hashlib
from collections.abc import Sequence
from pathlib import Path

from gamingcreator.application.ocr_frames import (
    DEFAULT_LANGUAGES,
    FullResolutionFrames,
    OcrEngine,
    ocr_summary,
)
from gamingcreator.application.screen_text_reports import MAX_CACHED_REPORT_BYTES
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.local_files import read_bounded, write_exclusive_text
from gamingcreator.infrastructure.local_reports import publish_new_report, refuse_report_output
from gamingcreator.infrastructure.ocr_reports import (
    MAX_EVERY as MAX_EVERY,
)
from gamingcreator.infrastructure.ocr_reports import (
    build_run_ocr_report as build_run_ocr_report,
)


async def execute_ocr_frames(
    project: Path,
    run_id: str,
    output: Path,
    frames: FullResolutionFrames,
    engine: OcrEngine,
    scratch: Path,
    *,
    every: int = 1,
    languages: Sequence[str] = DEFAULT_LANGUAGES,
) -> dict[str, object]:
    """CLI: read on-screen text of the run's frames and save the report to one new file."""
    report = await build_run_ocr_report(
        project,
        run_id,
        frames,
        engine,
        scratch,
        every=every,
        languages=languages,
        before_scan=lambda source: refuse_report_output(output, project, source),
    )
    target = publish_new_report(output, report)
    try:
        write_exclusive_text(
            target.with_name(target.name + ".sha256"),
            hashlib.sha256(read_bounded(target, MAX_CACHED_REPORT_BYTES)).hexdigest() + "\n",
        )
    except (OSError, ValueError):
        raise AppError(
            "input.report_output",
            "报告已保存，但整体校验回执保存失败，无法用于检索。",
            ExitCode.STORAGE,
        ) from None
    for line in ocr_summary(report):
        print(line)
    print(f"报告已保存：{target}")
    return report
