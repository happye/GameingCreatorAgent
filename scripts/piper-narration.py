"""Isolated child of the Linux local narration adapter. Never run as an installer."""

import json
import os
import sys
import wave
from importlib.metadata import version
from pathlib import Path


def offline(event: str, _args: tuple[object, ...]) -> None:
    if event in ("socket.connect", "socket.getaddrinfo", "socket.sendto"):
        raise RuntimeError("Network is not used for local narration.")


def main() -> None:
    if not (sys.flags.isolated and sys.flags.no_site and sys.flags.dont_write_bytecode):
        raise RuntimeError("This helper needs an isolated interpreter.")
    packages, model, output = map(Path, sys.argv[1:])
    os.environ.clear()
    os.environ["OMP_NUM_THREADS"] = "1"
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    sys.addaudithook(offline)
    sys.path.append(str(packages))
    if version("piper-tts") != "1.9.1" or version("onnxruntime") != "1.32.0":
        raise ValueError("Unexpected local package versions.")
    from piper_tts import PhonemeType, PiperVoice

    parts = json.loads(sys.stdin.buffer.read(100_001))
    voice = PiperVoice.load(model, use_cuda=False, download_dir=output.parent)
    if (
        voice.config.phoneme_type != PhonemeType.ESPEAK
        or voice.config.espeak_voice != "cmn"
        or voice.config.sample_rate != 22050
    ):
        raise ValueError("Unexpected phonemizer or sample clock.")
    ends = []
    with output.open("xb") as raw, wave.open(raw, "wb") as wav:
        wav.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
        for part in parts:
            before = wav.tell()
            if part.strip():
                for chunk in voice.synthesize(part):
                    if (chunk.sample_channels, chunk.sample_width, chunk.sample_rate) != (
                        1,
                        2,
                        22050,
                    ):
                        raise ValueError("Invalid PCM layout.")
                    wav.writeframesraw(chunk.audio_int16_bytes)
                if wav.tell() == before:
                    raise ValueError("No audio for a caption.")
            ends.append(wav.tell() * 2)
    print(json.dumps(ends))


if __name__ == "__main__":
    main()
