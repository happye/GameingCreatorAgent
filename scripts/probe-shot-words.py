"""T01. Extract measured local ASR word clocks from existing narration receipts."""

import asyncio
import hashlib
import json
import subprocess
import sys
import wave
from pathlib import Path
from types import SimpleNamespace

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.asr_models import load_pinned_asr_settings
from gamingcreator.infrastructure.local_asr import LocalAsrProvider

W = Path(".cache/scratch/shot95/t01")
JOBS = Path(".cache/workspace/creations/jobs")
VOICES = {
    "duck": "f44600e831bf4bf69e7c118c69559bc9",
    "fish": "1e2290b1eec343e2b1286b5e224b1021",
    "garden": "c2eb166a5a5b40b995249b003d7e6e73",
}


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    provider = LocalAsrProvider(Path.cwd(), load_pinned_asr_settings(Path.cwd()))
    asyncio.run(provider._validate_model(CancellationContext("t01", 300)))
    for key, job in VOICES.items():
        folder = JOBS / job / "result"
        receipt = json.loads((folder / "receipt.json").read_bytes())
        wav = folder / "narration.wav"
        assert receipt["jobId"] == job and receipt["wavSha256"] == digest(wav)
        with wave.open(str(wav)) as f:
            assert (
                f.getnframes() == receipt["audio"]["sampleCount"]
                and f.getframerate() == receipt["audio"]["sampleRate"]
            )
        target = W / key
        target.mkdir(parents=True, exist_ok=True)
        req = SimpleNamespace(
            audio_evidence=SimpleNamespace(artifact_path=wav), language="zh", game_terms=()
        )
        request = target / "request.json"
        payload = provider._worker_request_json(req, word_timestamps=True)
        out = target / "words.json"
        if out.exists():
            assert digest(out) == out.with_suffix(".json.sha256").read_text()
            record = json.loads(out.read_bytes())
            assert (
                record["receipt"] == digest(folder / "receipt.json")
                and record["request"] == hashlib.sha256(payload.encode()).hexdigest()
            )
            continue
        request.write_text(payload, encoding="utf8")
        result = subprocess.run(
            [
                sys.executable,
                "-B",
                "-I",
                "src/gamingcreator/infrastructure/asr_worker.py",
                str(request),
            ],
            capture_output=True,
            timeout=600,
            check=True,
        )
        data = json.loads(result.stdout)
        if not data.get("words"):
            raise RuntimeError(str(data)[:180])
        assert all(
            0 <= float(t["start"]) <= float(t["end"]) <= receipt["audio"]["durationSeconds"] + 0.1
            for t in data["words"]
        )
        out.write_text(
            json.dumps(
                dict(
                    version=1,
                    job=job,
                    receipt=digest(folder / "receipt.json"),
                    request=digest(request),
                    result=data,
                ),
                ensure_ascii=False,
            ),
            encoding="utf8",
        )
        out.with_suffix(".json.sha256").write_text(digest(out), encoding="ascii")
        print(key, len(data["words"]), "".join(t["text"] for t in data["words"])[:110], flush=True)


if __name__ == "__main__":
    import argparse
    import re

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--job", help="Use a saved local narration job instead of the calibration set")
    args = parser.parse_args()
    if args.job:
        if not re.fullmatch("[a-f0-9]{32}", args.job):
            parser.error("Invalid narration job identifier")
        VOICES = {args.job: args.job}
        W = Path(".cache/scratch/shot-words")
    main()
