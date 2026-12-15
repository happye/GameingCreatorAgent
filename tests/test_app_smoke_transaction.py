"""Portable transaction logic with controlled process fixtures, not a Windows acceptance run."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PWSH = shutil.which("pwsh")
pytestmark = pytest.mark.skipif(
    not PWSH or sys.platform != "linux", reason="Requires pwsh and the Linux launcher fixtures"
)
MARKER = ".gamingcreator-app.json"
RECEIPT = ".gamingcreator-install.json"
READY = "echo 'READY http://127.0.0.1:12345/studio'"


def executable(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("#!/bin/sh\nset -eu\n" + text + "\n", encoding="utf-8")
    path.chmod(0o755)


def launcher(path: Path, behavior: str) -> None:
    executable(
        path / "desktop/bin/GamingCreator.exe",
        """test "$1" = '--smoke'
test -z "${PYTHONPATH:-}"
mkdir -p .cache
echo 'preserve' > .cache/startup.log
"""
        + behavior,
    )


@pytest.fixture
def portable(tmp_path):
    # Run the actual transaction scripts. Only Windows APIs, the packaged
    # app and the already-built dependencies are represented by fixtures.
    source = tmp_path / "source tree"
    tools = tmp_path / "fixture-tools"
    executable(tools / "System32/subst.exe", "exit 0")
    executable(tools / "robocopy", 'mkdir -p "$2"\ncp -R "$1"/. "$2"/')
    executable(tools / "git", "echo fake-commit")
    for rel in (
        "scripts",
        ".tools/python/runtime",
        ".tools/ffmpeg/bin",
        ".tools/native",
        ".cache/models/faster-whisper",
        ".cache/models/multilingual-e5-small",
        "src/gamingcreator",
        ".venv/Lib/site-packages",
        "docs/references",
        "licenses",
    ):
        (source / rel).mkdir(exist_ok=True, parents=True)
    for script in ("app-smoke.ps1", "build-app.ps1", "install-app.ps1"):
        shutil.copyfile(ROOT / "scripts" / script, source / "scripts" / script)
    (source / "scripts/build-desktop.ps1").write_text("# launcher fixture", encoding="utf-8")
    for asset in (
        "config.example.json",
        "config.temporal.example.json",
        "config.detailed-v6.example.json",
        "docs/references/asr-models.json",
        "docs/references/asr-native-toolchain.json",
        "docs/references/embedding-model.json",
    ):
        (source / asset).write_text("{}", encoding="utf-8")
    (source / "toolchain.json").write_text('{"python":{"request":"runtime"}}', encoding="utf-8")
    (source / ".venv/pyvenv.cfg").write_text("home = fixture\n", encoding="utf-8")
    (source / "pyproject.toml").write_text('version = "1.0.0"\n', encoding="utf-8")
    # The packaging script invokes the notices helper in the bundled runtime.
    executable(
        source / ".venv/Scripts/python.exe",
        """if [ "${2:-}" != "" ] && [ "$(basename "$2")" = "collect-third-party-notices.py" ]; then
  mkdir -p "$6"
  echo '[]' > "$6/gaps.json"
fi""",
    )
    launcher(source, READY)

    def invoke(name, *args, expect=True):
        result = subprocess.run(
            [
                PWSH,
                "-NoProfile",
                "-NonInteractive",
                "-File",
                source / "scripts" / name,
                *args,
                "-Smoke",
                "-SmokeTimeoutMilliseconds",
                "800",
            ],
            cwd=tmp_path,
            env={
                **os.environ,
                "PATH": str(tools) + os.pathsep + os.environ["PATH"],
                "SystemRoot": str(tools),
                "PYTHONPATH": "not-the-app",
            },
            capture_output=True,
            text=True,
            timeout=20,
        )
        assert (result.returncode == 0) == expect, result.stdout + result.stderr
        return result

    build = tmp_path / "portable"
    invoke("build-app.ps1", "-Output", build)
    assert json.loads((build / MARKER).read_text())["smokePassed"] is True
    return source, build, tmp_path / "installed", invoke


def test_unready_rebuild_never_becomes_installable(portable):
    source, build, destination, invoke = portable
    launcher(source, "echo 'NOT READY http://127.0.0.1:12345/studio'")
    failure = invoke("build-app.ps1", "-Output", build, expect=False)
    assert "smoke test failed" in failure.stderr
    assert json.loads((build / MARKER).read_text())["incomplete"] is True
    assert (build / ".cache/startup.log").exists()
    refusal = invoke("install-app.ps1", "-Source", build, "-Destination", destination, expect=False)
    assert "unfinished build" in refusal.stderr
    assert not destination.exists()


def test_failed_launch_preserves_receipt_program_and_data(portable):
    _, build, destination, invoke = portable

    def install(ok):
        return invoke("install-app.ps1", "-Source", build, "-Destination", destination, expect=ok)

    destination.mkdir()  # An existing empty directory must also be retryable.
    launcher(build, "exit 9")
    assert "smoke test failed" in install(False).stderr
    assert (destination / ".cache/startup.log").exists()
    assert not (destination / RECEIPT).exists()
    launcher(build, READY)
    install(True)
    before = {
        name: (destination / name).read_bytes()
        for name in (MARKER, RECEIPT, "desktop/bin/GamingCreator.exe", ".venv/pyvenv.cfg")
    }
    assert json.loads(before[RECEIPT])["smokePassed"] is True
    note = destination / ".cache/mine.txt"
    note.write_text("mine", encoding="utf-8")
    for command, message in (
        (READY + "; exit 3", "smoke test failed"),
        ("exec sleep 20", "timed out"),
        ("echo 'READY http://127.0.0.1:65536/studio'", "smoke test failed"),
    ):
        launcher(build, command)
        assert message in install(False).stderr
        assert note.read_text() == "mine"
        for path, original in before.items():
            assert (destination / path).read_bytes() == original
        assert not list(destination.parent.glob("installed.*-*"))
    launcher(build, "echo upgrade; " + READY)
    install(True)
    assert json.loads((destination / RECEIPT).read_text())["upgradedFrom"]["version"] == "1.0.0"
    assert note.read_text() == "mine"


def test_desktop_build_smoke_bounds_host_and_inherited_pipes(tmp_path):
    """Run the real desktop smoke entry; only the compiler, SDK and host are fixtures."""
    source = tmp_path / "development tree"
    sdk = source / "docs/references"
    sdk.mkdir(parents=True)
    (sdk / "webview2-sdk.json").write_text('{"localDirectory":"fixture","files":{}}')
    scripts = source / "scripts"
    scripts.mkdir()
    for script in ("app-smoke.ps1", "build-desktop.ps1"):
        shutil.copyfile(ROOT / "scripts" / script, scripts / script)
    windows = tmp_path / "windows"
    executable(windows / "Microsoft.NET/Framework64/v4.0.30319/csc.exe", "exit 0")
    for command, expected in (
        (READY, "Smoke READY"),
        ("head -c 262144 /dev/zero >&2; " + READY, "Smoke READY"),
        ("echo 'NOT READY http://127.0.0.1:12345/studio'", "smoke test failed"),
        ("exec sleep 15", "timed out"),
        ("sleep 3 & " + READY, "timed out"),
    ):
        launcher(source, command)
        run = subprocess.run(
            [
                PWSH,
                "-NoProfile",
                "-NonInteractive",
                "-File",
                scripts / "build-desktop.ps1",
                "-Smoke",
                "-SmokeTimeoutMilliseconds",
                "800",
            ],
            cwd=tmp_path,
            env={**os.environ, "WINDIR": str(windows), "PYTHONPATH": "not-the-app"},
            capture_output=True,
            text=True,
            timeout=10,
        )
        assert (run.returncode == 0) == (expected == "Smoke READY"), run.stdout + run.stderr
        assert expected in run.stdout + run.stderr


def test_runtime_helper_checks_pinned_home_without_launching_python():
    run = subprocess.run(
        [PWSH, "-NoProfile", "-NonInteractive", "-File", ROOT / "scripts/test-desktop-runtime.ps1"],
        capture_output=True,
        text=True,
        timeout=30,
    )
    assert run.returncode == 0, run.stdout + run.stderr
    assert "PASS: relocation" in run.stdout
