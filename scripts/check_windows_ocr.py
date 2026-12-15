"""Independent Windows.Media.Ocr smoke check. No downloads, project or user media."""

import asyncio
import subprocess
import sys
import tempfile
from pathlib import Path

# Run the checked-out engine with isolated Python and no site-packages.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gamingcreator.application.ocr_frames import OcrBatch  # noqa: E402
from gamingcreator.application.providers import CancellationContext  # noqa: E402
from gamingcreator.domain.errors import AppError  # noqa: E402
from gamingcreator.infrastructure.windows_ocr import (  # noqa: E402
    WindowsOcrEngine,
    powershell_executable,
)

_DRAW = r"""
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Drawing
$bitmap = [Drawing.Bitmap]::new(840, 160)
$graphics = [Drawing.Graphics]::FromImage($bitmap)
$font = [Drawing.Font]::new('Arial', 56, [Drawing.FontStyle]::Bold, [Drawing.GraphicsUnit]::Pixel)
try {
    $graphics.Clear([Drawing.Color]::White)
    $graphics.TextRenderingHint = [Drawing.Text.TextRenderingHint]::AntiAliasGridFit
    $graphics.DrawString('SUPPLY OBJECTIVE', $font, [Drawing.Brushes]::Black, 52, 44)
    $bitmap.Save([IO.Path]::Combine($PWD.Path, 'hud.png'), [Drawing.Imaging.ImageFormat]::Png)
} finally {
    $font.Dispose()
    $graphics.Dispose()
    $bitmap.Dispose()
}
"""


def verify(batch: OcrBatch) -> None:
    if "en-US" not in batch.available_languages:
        raise ValueError("en-US recognizer unavailable; no language pack was installed.")
    if batch.failed or len(batch.readings) != 1:
        raise ValueError("Expected one successful recognition.")
    (reading,) = batch.readings
    if (reading.index, reading.language, reading.width, reading.height) != (0, "en-US", 840, 160):
        raise ValueError("Recognized image or language did not match the fixture.")
    if [line.text.split() for line in reading.lines] != [["SUPPLY", "OBJECTIVE"]]:
        raise ValueError("Did not recognize the exact two-word English HUD.")


def main() -> int:
    if sys.platform != "win32":
        print("UNVERIFIED: requires Windows.Media.Ocr.")
        return 2
    try:
        with tempfile.TemporaryDirectory(prefix="gamingcreator-ocr-") as directory:
            root = Path(directory)
            subprocess.run(
                [str(powershell_executable()), "-NoProfile", "-NonInteractive", "-Command", _DRAW],
                cwd=root,
                check=True,
                timeout=20,
            )
            engine = WindowsOcrEngine(root / "scratch")
            batch = asyncio.run(
                engine.recognize(
                    [root / "hud.png"], ("en-US",), CancellationContext("synthetic-hud", 60)
                )
            )
            verify(batch)
            print(f"PASS: {engine.identity().platform}; Windows.Media.Ocr en-US: SUPPLY OBJECTIVE.")
    except (AppError, OSError, subprocess.SubprocessError, ValueError) as error:
        print("UNVERIFIED:", error.code if isinstance(error, AppError) else str(error))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
