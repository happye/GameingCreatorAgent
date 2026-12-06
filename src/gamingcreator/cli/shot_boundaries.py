"""CLI output for the local shot-boundary report."""

from pathlib import Path

from gamingcreator.application.shot_boundaries import ShotDetector, shot_summary
from gamingcreator.infrastructure.local_reports import publish_new_report, refuse_report_output
from gamingcreator.infrastructure.shot_reports import (
    build_run_shot_report as build_run_shot_report,
)
from gamingcreator.infrastructure.shot_reports import (
    saved_frames as saved_frames,
)


async def execute_detect_shots(
    project: Path, run_id: str, output: Path, detector: ShotDetector
) -> dict[str, object]:
    """CLI: scan the run's footage and save the report to one new file."""
    report = await build_run_shot_report(
        project,
        run_id,
        detector,
        before_scan=lambda source: refuse_report_output(output, project, source),
    )
    target = publish_new_report(output, report)
    for line in shot_summary(report):
        print(line)
    print(f"报告已保存：{target}")
    return report
