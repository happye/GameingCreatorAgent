import ast
from pathlib import Path

import pytest


def imported_modules(source: str, package_parts: list[str]) -> list[str]:
    modules = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            modules.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = package_parts[: len(package_parts) - node.level + 1] if node.level else []
            parent = [*base, *(node.module.split(".") if node.module else [])]
            modules.extend(".".join([*parent, alias.name]) for alias in node.names)
    return modules


@pytest.mark.parametrize(
    "source",
    ["from gamingcreator import infrastructure", "from .. import infrastructure"],
)
def test_import_check_detects_package_aliases(source: str) -> None:
    assert "gamingcreator.infrastructure" in imported_modules(source, ["gamingcreator", "domain"])


def test_import_check_detects_relative_ui_to_cli_import() -> None:
    modules = imported_modules("from ..cli.main import execute_search", ["gamingcreator", "ui"])
    assert "gamingcreator.cli.main.execute_search" in modules


def test_imports_follow_layer_direction_and_domain_has_no_io_dependencies() -> None:
    source_root = Path(__file__).resolve().parents[1] / "src" / "gamingcreator"
    allowed = {
        "domain": {"domain"},
        "application": {"application", "domain"},
        "infrastructure": {"infrastructure", "application", "domain"},
        "cli": {"cli", "infrastructure", "application", "domain"},
        "ui": {"ui", "infrastructure", "application", "domain"},
    }
    forbidden_domain = {"sqlite3", "subprocess", "httpx", "requests", "faster_whisper"}
    # Known violations, each tied to a tech-debt row; the list may only shrink.
    # TD031. Only the named imports are grandfathered, even in these files.
    cli_main = "gamingcreator.cli.main"
    legacy_symbols = {
        "ui/benchmark_workflow.py": {
            "execute_benchmark",
            "execute_bind_benchmark",
            "execute_freeze_benchmark",
        },
        "ui/media_preparation.py": {
            "_media_preparation_config",
            "execute_prepare_media_batch",
            "require_resumable_project",
        },
        "ui/service.py": {
            "execute_project_detail_match",
            "execute_project_search",
            "execute_search",
            "execute_search_detail_match",
        },
    }
    known = {
        (path, f"{cli_main}.{symbol}")
        for path, symbols in legacy_symbols.items()
        for symbol in symbols
    }
    encountered = set()
    violations = []
    for path in source_root.rglob("*.py"):
        relative = path.relative_to(source_root)
        layer = relative.parts[0]
        if layer not in allowed:
            continue
        package_parts = ["gamingcreator", *relative.parts[:-1]]
        for imported in imported_modules(path.read_text(encoding="utf-8"), package_parts):
            if imported == "gamingcreator.__version__" and layer == "cli":
                continue
            parts = imported.split(".")
            if layer == "domain" and parts[0] in forbidden_domain:
                violations.append(f"{relative}: domain imports {imported}")
            if len(parts) >= 2 and parts[0] == "gamingcreator" and parts[1] not in allowed[layer]:
                exception = (relative.as_posix(), imported)
                if exception in known:
                    encountered.add(exception)
                else:
                    violations.append(f"{relative}: forbidden layer import {imported}")
    for path_name, module in sorted(known - encountered):
        violations.append(f"{path_name}: remove obsolete layer exception for {module}")
    assert not violations, "\n".join(violations)
