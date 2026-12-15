"""Exercise real installed en-US SAPI synthesis and both sampled sentence extents."""

import asyncio
import json
import struct
import sys
import tempfile
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from gamingcreator.application.narration import (  # noqa: E402
    LocalVoice,
    NarrationArtifact,
    NarrationRequest,
)
from gamingcreator.application.providers import CancellationContext  # noqa: E402
from gamingcreator.domain.errors import AppError  # noqa: E402
from gamingcreator.infrastructure import sapi_narration as sapi  # noqa: E402

PARTS = ("Welcome to the garden.", " Follow the river.")


def english_voice(voices: tuple[LocalVoice, ...]) -> LocalVoice:
    for voice in voices:
        tags = {tag.strip().lower() for tag in voice.language.split(";")}
        if voice.engine == "windows-sapi" and tags.intersection({"409", "0409", "en-us"}):
            return voice
    raise ValueError("No installed en-US SAPI voice. No voice pack was installed.")


def verify(asset: NarrationArtifact, voice: LocalVoice) -> None:
    if (
        asset.voice != voice
        or asset.voice.engine != "windows-sapi"
        or sapi.read_narration_artifact(asset.directory, asset.receipt_sha256) != asset
        or json.loads(asset.receipt_path.read_text("utf-8"))["licenseStatus"] != "unknown"
        or (asset.sample_rate, asset.channels, asset.sample_width) != (22050, 1, 2)
        or tuple(part.text for part in asset.caption_spans) != PARTS
    ):
        raise ValueError("Unexpected SAPI identity, receipt, sample format or sentence text.")
    with wave.open(str(asset.wav_path), "rb") as wav:
        for part in asset.caption_spans:
            count = part.end_sample - part.start_sample
            if wav.tell() != part.start_sample or count <= 0:
                raise ValueError("Missing or discontinuous sentence timing.")
            audio = wav.readframes(count)
            # Reject an all-zero sentence, including the case of a silent second
            # chunk in an otherwise audible recording. This is not a speech score.
            if len(audio) != 2 * count or not any(
                abs(sample) > 128 for (sample,) in struct.iter_unpack("<h", audio)
            ):
                raise ValueError("Silent or truncated sentence.")
        if wav.tell() != asset.sample_count or wav.readframes(1):
            raise ValueError("Sentence boundaries do not cover the WAV.")


async def run(root: Path) -> NarrationArtifact:
    context = CancellationContext("sapi-synthetic", 60)
    voice = english_voice(await sapi.list_local_voices(context))
    request = NarrationRequest("smoke-request", "synthetic", "".join(PARTS), voice.voice_id)
    artifact = await sapi.synthesize_local_narration(request, root / "recording", context)
    verify(artifact, voice)
    return artifact


def main() -> int:
    if sys.platform != "win32":
        print("UNVERIFIED: requires Windows SAPI.")
        return 2
    try:
        with tempfile.TemporaryDirectory(prefix="gamingcreator-sapi-") as directory:
            artifact = asyncio.run(run(Path(directory)))
            ends = [part.end_sample for part in artifact.caption_spans]
            print(
                f"PASS: SAPI en-US, 22050 Hz mono, two non-silent sentences ending at {ends} samples."
            )
    except (AppError, OSError, ValueError, wave.Error) as error:
        print("UNVERIFIED:", error.code if isinstance(error, AppError) else str(error))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
