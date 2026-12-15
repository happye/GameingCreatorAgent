"""An absent recognizer or a different reading must never count as a pass."""

import runpy
import subprocess
import sys
from dataclasses import replace
from pathlib import Path

import pytest

from gamingcreator.application.ocr_frames import OcrBatch
from gamingcreator.domain.ocr_frames import OcrLine, OcrReading

CHECK = Path(__file__).resolve().parents[1] / "scripts" / "check_windows_ocr.py"


def test_engine_check_requires_real_words_and_language(monkeypatch):
    monkeypatch.setattr(sys, "path", sys.path.copy())
    verify = runpy.run_path(str(CHECK))["verify"]
    reading = OcrReading(0, "en-US", 840, 160, (OcrLine("SUPPLY OBJECTIVE", ()),))
    batch = OcrBatch(("en-US",), (reading,), frozenset())
    verify(batch)
    for changed in (
        replace(batch, available_languages=()),
        replace(batch, readings=()),
        replace(batch, failed=frozenset({0})),
        replace(batch, readings=(replace(reading, width=80),)),
        replace(batch, readings=(replace(reading, language="en-GB"),)),
        replace(batch, readings=(replace(reading, lines=(OcrLine("SUPPLY 0BJECTIVE", ()),)),)),
    ):
        with pytest.raises(ValueError):
            verify(changed)


@pytest.mark.skipif(sys.platform == "win32", reason="only verifies the non-Windows refusal")
def test_isolated_interpreter_does_not_report_windows_ocr_on_other_platforms():
    run = subprocess.run(
        [sys.executable, "-I", "-S", "-B", str(CHECK)],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert run.returncode == 2 and run.stdout.startswith("UNVERIFIED:") and not run.stderr
