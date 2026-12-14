"""A release inspection reads a fixed set of files without running or certifying the app."""

import hashlib
import importlib.util
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/portable-readiness.py"
SPEC = importlib.util.spec_from_file_location("portable_readiness", SCRIPT)
reader = importlib.util.module_from_spec(SPEC)
assert SPEC.loader is not None
SPEC.loader.exec_module(reader)


def write(root, name, data):
    path = root / name
    path.parent.mkdir(exist_ok=True, parents=True)
    path.write_bytes(data if isinstance(data, bytes) else json.dumps(data).encode())
    return path


@pytest.fixture
def app(tmp_path):
    marker = dict(
        schemaVersion="gamingcreator-app-v1",
        builtAt="2026-12-01T03:00:00.1234567Z",
        version="0.1.0",
        commit="a" * 40,
        smokePassed=True,
        bytes=123,
    )
    write(tmp_path, reader.APP, marker)
    write(tmp_path, "licenses/THIRD-PARTY-NOTICES.md", b"# Test")
    write(tmp_path, "licenses/gaps.json", [])
    for path in reader.PROGRAM:
        write(tmp_path, path, b"not executable")
    for manifest, (directory, names) in reader.MODELS.items():
        rows = []
        revision = "b" * 40
        for name in sorted(names):
            body = name.encode()
            write(tmp_path, f"models/{directory}/{revision}/{name}", body)
            rows.append(dict(name=name, size=len(body), sha256=hashlib.sha256(body).hexdigest()))
        write(
            tmp_path,
            "docs/references/" + manifest,
            dict(schemaVersion=1, revision=revision, files=rows, **reader.MODEL_SETTINGS[manifest]),
        )
    return tmp_path, marker


def test_read_only_cli_with_smoke_is_not_a_release_certificate(app):
    root, marker = app
    write(
        root,
        reader.INSTALL,
        dict(
            marker,
            schemaVersion="gamingcreator-install-v1",
            installedAt="2026-12-02T00:00:00Z",
            source="PRIVATE_SOURCE",
            startMenuShortcut="PRIVATE_SHORTCUT",
            upgradedFrom=None,
        ),
    )
    write(root, ".cache/creations/private.txt", b"PRIVATE_NOTE")

    def snapshot():
        return {p: (p.stat().st_mtime_ns, p.stat().st_size) for p in root.rglob("*")}

    before = snapshot()
    result = subprocess.run(
        [sys.executable, "-I", "-B", SCRIPT, "--root", root, "--json"],
        check=True,
        capture_output=True,
    )
    assert before == snapshot()
    assert b"PRIVATE" not in result.stdout and not result.stderr
    report = json.loads(result.stdout)
    assert report["issues"] == 0 and report["releaseStatus"] == "not_verified"
    assert all(check["ok"] for check in report["checks"])
    for pending in ("签名", "再分发", "J3"):
        assert any(pending in message for message in report["manualReview"])


def test_incomplete_or_wrong_copy_never_reuses_smoke(app):
    root, marker = app
    assert reader.inspect(root)["issues"] == 0
    write(root, reader.APP, dict(marker, bytes=40970.0))
    assert reader.inspect(root)["issues"] == 0
    for count in (1.25, float("inf"), float("nan"), 0, True):
        write(root, reader.APP, dict(marker, bytes=count))
        assert reader.inspect(root)["issues"] == 1
    for patch in ({"incomplete": True}, {"smokePassed": 1}, {"commit": ""}, {"bytes": False}):
        write(root, reader.APP, dict(marker, **patch))
        assert reader.inspect(root)["issues"] == 1
    write(root, reader.APP, marker)
    write(
        root,
        reader.INSTALL,
        dict(marker, schemaVersion="gamingcreator-install-v1", commit="c" * 40),
    )
    assert reader.inspect(root)["issues"] == 1
    installed = dict(marker, schemaVersion="gamingcreator-install-v1")
    for patch in (
        {},
        {"installedAt": "bad"},
        {"installedAt": marker["builtAt"], "builtAt": "2026-12-01T03:00:00.1234568Z"},
    ):
        write(root, reader.INSTALL, dict(installed, **patch))
        assert reader.inspect(root)["issues"] == 1
    write(root, reader.INSTALL, b'{"smokePassed":true,"smokePassed":false}')
    assert reader.inspect(root)["issues"] == 1


def test_corrupt_model_and_gaps_report_repair_without_writes(app, capsys):
    root, _ = app
    model = next((root / "models").rglob("model.bin"))
    model.write_bytes(b"x" * model.stat().st_size)
    write(root, "licenses/gaps.json", [{"component": "A", "reason": "B"}])
    (root / reader.PROGRAM[0]).unlink()
    assert reader.main(["--root", str(root)]) == 1
    output = capsys.readouterr().out
    assert "3 项待处理" in output
    assert "1 项待确认" in output and "model.bin SHA-256" in output
    assert "GamingCreator.exe" in output
    write(root, "licenses/gaps.json", [None])
    assert "许可缺口清单格式无效" in str(reader.inspect(root))


def test_no_traversal_or_symlinked_inputs(app):
    root, _ = app
    pin = root / "docs/references/asr-models.json"
    doc = json.loads(pin.read_bytes())
    doc["files"][0]["name"] = "../../../private"
    write(root, pin, doc)
    assert reader.inspect(root)["issues"] == 1
    gap = root / "licenses/gaps.json"
    external = gap.with_name("other.json")
    gap.rename(external)
    try:
        gap.symlink_to(external)
    except OSError:
        pytest.skip("No symlink capability on this host")
    assert reader.inspect(root)["issues"] == 2


def test_invalid_model_identity_and_undecodable_notices_do_not_pass(app):
    root, _ = app
    for name, patch in (
        ("asr-models.json", {"model": None}),
        ("embedding-model.json", {"modelFile": "wrong.onnx"}),
    ):
        path = root / "docs/references" / name
        write(root, path, {**json.loads(path.read_bytes()), **patch})
    write(root, "licenses/THIRD-PARTY-NOTICES.md", bytes([255]))
    assert reader.inspect(root)["issues"] == 3
