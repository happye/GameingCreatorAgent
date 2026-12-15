"""The isolated SAPI check must require a real token and two audible timed parts."""

import asyncio
import json
import runpy
import subprocess
import sys
import wave
from pathlib import Path

import pytest

from gamingcreator.application.narration import LocalVoice
from gamingcreator.infrastructure import sapi_narration as sapi

CHECK = Path(__file__).resolve().parents[1] / "scripts" / "check_windows_sapi.py"


@pytest.fixture
def probe(monkeypatch):
    monkeypatch.setattr(sys, "path", sys.path.copy())
    return runpy.run_path(str(CHECK))


def test_no_fallback_to_another_language_or_engine(probe):
    pick = probe["english_voice"]
    other = (
        LocalVoice("wrong", "English", "1409;804"),
        LocalVoice("paid", "English", "409", "cosyvoice-v3-flash"),
    )
    with pytest.raises(ValueError, match="en-US"):
        pick(other)
    for language in ("409", "0409", "en-US", "804; 0409"):
        voice = LocalVoice("english", "Fixture", language)
        assert pick((*other, voice)) == voice


@pytest.mark.parametrize("silent", [None, 0, 1])
def test_probe_checks_each_cue_not_only_whole_file(probe, monkeypatch, tmp_path, silent):
    async def invoke(mode, path, context):
        if mode == "list":
            return b'[{"voiceId":"token","description":"Voice","language":"409"}]'
        request = json.loads(path.read_text(encoding="utf-8"))
        assert mode == "synthesize" and request["voiceId"] == "token"
        assert request["captionParts"] == list(probe["PARTS"])
        with wave.open(request["wavPath"], "wb") as wav:
            wav.setparams((1, 2, 22050, 0, "NONE", "not compressed"))
            for i in (0, 1):
                wav.writeframes((b"\0\0" if i == silent else b"\0\x01") * 2205)
        return b'{"chunkEndBytes": [4410, 8820]}'

    monkeypatch.setattr(sapi, "_invoke", invoke)
    if silent is None:
        assert asyncio.run(probe["run"](tmp_path)).sample_count == 4410
    else:
        with pytest.raises(ValueError, match="Silent"):
            asyncio.run(probe["run"](tmp_path))


@pytest.mark.skipif(sys.platform == "win32", reason="only verifies the non-Windows refusal")
def test_non_windows_has_no_pass():
    run = subprocess.run(
        [sys.executable, "-I", "-S", "-B", str(CHECK)],
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert run.returncode == 2 and run.stdout.startswith("UNVERIFIED:") and not run.stderr
