"""Third-party notices collector covers packaged dist-info from on-disk files only."""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts/collect-third-party-notices.py"


def _load():
    spec = importlib.util.spec_from_file_location("collect_third_party_notices", SCRIPT)
    assert spec and spec.loader
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def test_collector_covers_every_packaged_dist_info(tmp_path: Path) -> None:
    module = _load()
    output = tmp_path / "licenses"
    rows, gaps = module.collect(ROOT, output)
    assert (output / "THIRD-PARTY-NOTICES.md").is_file()
    assert (output / "notices.json").is_file()
    names = {row.name.lower() for row in rows}
    site = ROOT / ".venv/Lib/site-packages"
    packaged = module._packaged_dist_infos(site)
    assert packaged, "expected a local venv site-packages for this offline test"
    for dist_info in packaged:
        meta_name, _, _ = module._read_metadata(dist_info)
        assert meta_name.lower() in names, dist_info.name
    missing = [row for row in rows if row.status == "missing_license_file"]
    gap_text = " ".join(gap["component"].lower() for gap in gaps)
    for row in missing:
        tokens = [
            row.name.lower(),
            row.name.split("/")[-1].lower(),
            row.name.replace("/", " ").lower(),
        ]
        assert any(token and token in gap_text for token in tokens), (row.name, gap_text)


def test_collector_copies_pep639_license_tree(tmp_path: Path) -> None:
    module = _load()
    anyio = ROOT / ".venv/Lib/site-packages/anyio-4.15.1.dist-info"
    if not anyio.is_dir():
        pytest.skip("anyio dist-info missing")
    files = module._license_files(anyio)
    assert any(path.name.upper().startswith("LICEN") for path in files)
    output = tmp_path / "licenses"
    module.collect(ROOT, output)
    copied = list((output / "sources/python").rglob("LICENSE*")) + list(
        (output / "sources/python").rglob("LICENCE*")
    )
    assert copied, "expected copied LICENSE/LICENCE files under sources/python"


def test_install_fixture_requires_licenses_part() -> None:
    text = (ROOT / "scripts/install-app.ps1").read_text(encoding="utf-8")
    assert "'licenses'" in text
    build = (ROOT / "scripts/build-app.ps1").read_text(encoding="utf-8")
    assert "'licenses'" in build
    assert "collect-third-party-notices.py" in build


def test_offline_collector_packs_only_exact_upstream_releases_without_local_notices(tmp_path):
    pins = {
        (
            "ctranslate2",
            "4.8.2",
        ): "54aa79d9fe3c09e67a16dcd95b9e88676405a6ec174efda31036983cf7672ecb",
        (
            "flatbuffers",
            "25.12.19",
        ): "cfc7749b96f63bd31c3c42b5c471bf756814053e847c10f3eb003417bc523d30",
        (
            "tokenizers",
            "0.23.2",
        ): "c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4",
    }
    repository = tmp_path / "fixture"
    output = tmp_path / "app" / "licenses"
    repo_texts = Path("docs/references/python-license-texts")
    shutil.copytree(ROOT / repo_texts, repository / repo_texts)
    site = repository / ".venv/Lib/site-packages"
    for name, version in pins:
        dist = site / f"{name}-{version}.dist-info"
        dist.mkdir(parents=True)
        shutil.copy2(ROOT / "licenses/sources/python" / f"{name}-{version}" / "METADATA", dist)

    def collect():
        subprocess.run(
            [
                sys.executable,
                "-B",
                str(SCRIPT),
                "--repository",
                str(repository),
                "--output",
                str(output),
            ],
            check=True,
            capture_output=True,
        )
        rows = json.loads((output / "notices.json").read_bytes())
        gaps = json.loads((output / "gaps.json").read_bytes())
        return {(r["name"].lower(), r["version"]): r for r in rows}, gaps

    rows, gaps = collect()
    for (name, version), digest in pins.items():
        row = rows[(name, version)]
        assert row["status"] == "ok"
        assert row["source_file"] == (repo_texts / name / version / "LICENSE").as_posix()
        assert row["copied_to"] == f"sources/python/{name}-{version}/licenses/LICENSE"
        assert hashlib.sha256((output / row["copied_to"]).read_bytes()).hexdigest() == digest
        assert not any(g["component"] == f"{name} {version}" for g in gaps)
    (native,) = [g for g in gaps if g["component"] == "CTranslate2 4.8.2 bundled native DLLs"]
    assert "cudnn64_9.dll" in native["reason"] and "libiomp5md.dll" in native["reason"]

    notice = site / "tokenizers-0.23.2.dist-info/licenses/NOTICE"
    notice.parent.mkdir()
    notice.write_bytes(b"actual wheel notice takes precedence")
    (repository / repo_texts / "flatbuffers/25.12.19/LICENSE").unlink()
    wrong = site / "ctranslate2-4.8.3.dist-info"
    wrong.mkdir()
    (wrong / "METADATA").write_text("Name: ctranslate2\nVersion: 4.8.3\n", encoding="utf-8")

    rows, gaps = collect()
    tokenizers = rows["tokenizers", "0.23.2"]
    assert tokenizers["status"] == "ok"
    assert (output / tokenizers["copied_to"]).read_bytes() == notice.read_bytes()
    assert not (output / "sources/python/tokenizers-0.23.2/licenses/LICENSE").exists()
    for name, version in (("ctranslate2", "4.8.3"), ("flatbuffers", "25.12.19")):
        assert rows[name, version]["status"] == "missing_license_file"
        assert any(g["component"] == f"{name} {version}" for g in gaps)
