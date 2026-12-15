"""Read-only offline inspection of a portable or installed Gaming Creator copy."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from collections.abc import Callable
from datetime import datetime
from functools import partial
from pathlib import Path, PureWindowsPath
from typing import Any

APP = ".gamingcreator-app.json"
INSTALL = ".gamingcreator-install.json"
VENV = ".venv/pyvenv.cfg"
UI = ".venv/Lib/site-packages/gamingcreator/ui"
PROGRAM = (
    "desktop/bin/GamingCreator.exe",
    ".venv/Scripts/python.exe",
    f"{UI}/__main__.py",
    f"{UI}/server.py",
    f"{UI}/static/studio.html",
    f"{UI}/static/studio.css",
    f"{UI}/static/studio/main.js",
    ".tools/ffmpeg/bin/ffmpeg.exe",
    ".tools/ffmpeg/bin/ffprobe.exe",
)
# Only these bundled model assets may be read; never follow paths supplied by a manifest.
MODELS = {
    "asr-models.json": (
        "faster-whisper/tiny",
        {"model.bin", "config.json", "tokenizer.json", "vocabulary.txt"},
    ),
    "embedding-model.json": (
        "multilingual-e5-small",
        {
            "onnx/model_quantized.onnx",
            "config.json",
            "tokenizer.json",
            "tokenizer_config.json",
            "special_tokens_map.json",
        },
    ),
}
MODEL_SETTINGS: dict[str, dict[str, str | int]] = {
    "asr-models.json": {"model": "Systran/faster-whisper-tiny"},
    "embedding-model.json": {
        "model": "Xenova/multilingual-e5-small",
        "modelFile": "onnx/model_quantized.onnx",
        "dimension": 384,
        "maxTokens": 512,
        "normalization": "l2",
        "pooling": "attention-mask-mean",
        "queryPrefix": "query: ",
        "documentPrefix": "passage: ",
    },
}
MANUAL = [
    "代码签名未核验：在 Windows 检查启动器 Authenticode 状态与预期发布者。",
    "再分发许可未核验：逐项审查第三方声明、模型权重及运行库授权，零缺口也不是授权。",
    "J3 未核验：在干净 Windows 用普通账户实测安装、打开工作台、导出、升级与保留数据。",
]


def _path(root: Path, relative: str) -> Path:
    file = root / relative
    if any(item.is_symlink() or item.is_junction() for item in (*reversed(file.parents), file)):
        raise ValueError("路径含链接或联接点")
    return file


def _file(root: Path, relative: str, limit: int = 512 << 20) -> Path:
    path = _path(root, relative)
    if not path.is_file() or not 0 < path.stat().st_size <= limit:
        raise ValueError("文件缺失、为空或超过读取上限")
    return path


def _unique(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    if len(dict(pairs)) != len(pairs):
        raise ValueError("JSON 字段重复")
    return dict(pairs)


def _document(root: Path, name: str) -> Any:
    raw = _file(root, name, 2 << 20).read_text(encoding="utf-8-sig")
    try:
        return json.loads(raw, object_pairs_hook=_unique)
    except (ValueError, RecursionError) as error:
        raise ValueError("JSON 损坏或字段重复") from error


def _timestamp(value: str) -> tuple[datetime, str]:
    # PowerShell serializes .NET timestamps with up to seven fractional digits.
    # datetime alone truncates the last 100 ns and can equate different builds.
    parts = re.fullmatch(
        r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
        r"(?:\.([0-9]{1,7}))?(?:Z|[+-][0-9]{2}:[0-9]{2})",
        value,
    )
    if not parts:
        raise ValueError("时间格式或时区无效")
    try:
        return datetime.fromisoformat(value), (parts[1] or "").ljust(7, "0")[-1]
    except ValueError as error:
        raise ValueError("时间无效") from error


def _stamp(row: dict[str, Any]) -> tuple[str, str, tuple[datetime, str]]:
    version, commit = row["version"], row["commit"]
    if not re.fullmatch(r"[0-9][0-9A-Za-z.+_-]{0,63}", version) or not re.fullmatch(
        r"[a-f0-9]{40}", commit
    ):
        raise ValueError("版本或提交编号无效")
    return version, commit, _timestamp(row["builtAt"])


def _receipt(root: Path, installed: bool) -> str:
    name = INSTALL if installed else APP
    if installed and not _path(root, name).exists():
        return "无安装回执，按便携包检查；不证明已安装"
    row = _document(root, name)
    schema = "gamingcreator-install-v1" if installed else "gamingcreator-app-v1"
    if not isinstance(row, dict) or row.get("schemaVersion") != schema:
        raise ValueError("回执格式无效")
    if row.get("incomplete", False) is not False:
        raise ValueError("构建未完成")
    stamp = _stamp(row)
    if installed:
        _timestamp(row["installedAt"])
        if stamp != _stamp(_document(root, APP)):
            raise ValueError("与构建时间、版本或提交编号不符")
        if row.get("upgradedFrom") is not None:
            _stamp(row["upgradedFrom"])
    # Older Measure-Object -Sum receipts encode whole-byte counts as JSON doubles.
    elif (
        type(row["bytes"]) not in (int, float)
        or row["bytes"] <= 0
        or (type(row["bytes"]) is float and not row["bytes"].is_integer())
    ):
        raise ValueError("构建大小无效")
    if row.get("smokePassed") is not True:
        raise ValueError("没有成功的启动自检记录，请在 Windows 使用 -Smoke")
    return f"{stamp[0]} · {stamp[1]} · 有启动自检记录"


def _digest(file: Path) -> str:
    with file.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def _program(root: Path, item: str) -> str:
    return "SHA-256 " + _digest(_file(root, item))


def _runtime_request(root: Path) -> str:
    # The host locates the app by this marker. Only the builder's CPython
    # basename is admissible, never a path or a download URL from the file.
    manifest = _document(root, "toolchain.json")
    if (
        not isinstance(manifest, dict)
        or type(manifest.get("schemaVersion")) is not int
        or manifest["schemaVersion"] != 1
        or manifest.get("platform") != "windows-x86_64"
    ):
        raise ValueError("工具链清单版本或平台不符")
    runtime = manifest["python"]
    version = runtime["version"]
    if not isinstance(version, str) or not re.fullmatch(r"3\.13\.(?:0|[1-9][0-9]{0,2})", version):
        raise ValueError("应用需要 CPython 3.13 的完整版本号")
    request = f"cpython-{version}-windows-x86_64-none"
    if runtime["request"] != request:
        raise ValueError("解释器目录名与版本或平台不符")
    return request


def _venv(root: Path, request: str | None) -> str:
    # Parse as text only. Never stat/resolve/test the configured home: it may
    # point to a previous build directory, another disk, or a network share.
    raw = _file(root, VENV, 64 << 10).read_text(encoding="utf-8")
    values: dict[str, str] = {}
    for line in raw.splitlines():
        if not line.strip() or line.lstrip().startswith(("#", ";")):
            continue
        key, sep, value = line.partition("=")
        field = key.strip().lower()
        if (
            not sep
            or not field
            or "\x00" in line
            or field in values
            or (field.startswith("home") and (field != "home" or key != key.lstrip()))
        ):
            raise ValueError("虚拟环境配置字段无效或重复")
        values[field] = value.strip()
    if values.get("implementation", "CPython") != "CPython":
        raise ValueError("虚拟环境并非 CPython")
    if values.get("include-system-site-packages", "").lower() != "false":
        raise ValueError("未确认虚拟环境隔离系统包")
    if request and any(
        k in values and values[k] != request.split("-")[1] for k in ("version", "version_info")
    ):
        raise ValueError("虚拟环境版本与工具链清单不符")
    home = PureWindowsPath(values.get("home", ""))
    local = PureWindowsPath(str(root))
    absolute = home.is_absolute() and re.fullmatch("[a-zA-Z]:", home.drive) is not None
    # An offline inspection can also run against a locally assembled POSIX fixture.
    if not home.drive and not local.drive:
        absolute = values.get("home", "").startswith("/")
    if not absolute or ".." in home.parts or len(home.parts) < 4:
        raise ValueError("home 不是随包解释器的绝对目录")
    if request and PureWindowsPath(*home.parts[-3:]) != PureWindowsPath(
        ".tools", "python", request
    ):
        raise ValueError("home 与随包解释器版本不符")
    if request and home != local / ".tools" / "python" / request:
        return "home 与当前包位置不同，新宿主启动时将按固定版本迁移；旧宿主可能继续使用旧解释器。未探测旧路径。"
    return "已核对本地配置格式；未启动解释器"


def _model(root: Path, manifest: str) -> str:
    directory, allowed = MODELS[manifest]
    pin = _document(root, "docs/references/" + manifest)
    revision = pin["revision"]
    if (
        type(pin["schemaVersion"]) is not int
        or pin["schemaVersion"] != 1
        or not re.fullmatch(r"[a-f0-9]{40}", revision)
    ):
        raise ValueError("模型清单版本无效")
    if any(pin.get(k) != v for k, v in MODEL_SETTINGS[manifest].items()):
        raise ValueError("模型标识或运行参数不符")
    rows = pin["files"]
    if (
        not isinstance(rows, list)
        or len(rows) != len(allowed)
        or {row["name"] for row in rows} != allowed
    ):
        raise ValueError("模型清单缺项、重复或含未允许的路径")
    for row in rows:
        name = row["name"]
        asset = _file(root, f"models/{directory}/{revision}/{name}")
        if type(row["size"]) is not int or row["size"] != asset.stat().st_size:
            raise ValueError(f"{name} 字节数与清单不符")
        if _digest(asset) != row["sha256"]:
            raise ValueError(f"{name} SHA-256 与清单不符")
    return f"{revision} · {len(rows)} 个文件与包内清单一致（不检查缓存覆盖）"


def _notices(root: Path, name: str) -> str:
    file = _file(root, name, 2 << 20)
    if not file.read_text(encoding="utf-8-sig").strip():
        raise ValueError("第三方声明没有正文")
    return f"{file.stat().st_size} 字节"


def _gaps(root: Path) -> str:
    rows = _document(root, "licenses/gaps.json")
    if not isinstance(rows, list) or any(
        not isinstance(row, dict)
        or any(
            not isinstance(row.get(k), str) or not row[k].strip() for k in ("component", "reason")
        )
        for row in rows
    ):
        raise ValueError("许可缺口清单格式无效")
    if rows:
        raise ValueError(f"有 {len(rows)} 项待确认，请查阅 licenses/gaps.json")
    return "记录 0 项缺口，仍需人工复核"


def inspect(root: Path) -> dict[str, Any]:
    root = root.absolute()
    checks = []

    def check(label: str, run: Callable[[], str]) -> str | None:
        try:
            message = run()
        except (OSError, UnicodeError, TypeError, KeyError, OverflowError):
            message = "读取失败或缺少必要字段"
        except ValueError as error:
            message = str(error)
        else:
            checks.append({"check": label, "ok": True, "detail": message})
            return message
        checks.append({"check": label, "ok": False, "detail": message})
        return None

    check(APP, lambda: _receipt(root, False))
    check(INSTALL, lambda: _receipt(root, True))
    request = check("toolchain.json", lambda: _runtime_request(root))
    if request:
        runtime = f".tools/python/{request}/python.exe"
        check(runtime, partial(_program, root, runtime))
    check(VENV, lambda: _venv(root, request))
    for item in PROGRAM:
        check(item, partial(_program, root, item))
    for manifest in MODELS:
        check(manifest, partial(_model, root, manifest))
    notices = "licenses/THIRD-PARTY-NOTICES.md"
    check(notices, lambda: _notices(root, notices))
    check("licenses/gaps.json", lambda: _gaps(root))
    return {
        "schemaVersion": "gamingcreator-portable-readiness-v1",
        "checks": checks,
        "issues": sum(not entry["ok"] for entry in checks),
        "manualReview": MANUAL,
        "releaseStatus": "not_verified",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, required=True, help="Portable or installed app folder")
    parser.add_argument("--json", action="store_true", help="Print a local evidence report as JSON")
    args = parser.parse_args(argv)
    result = inspect(args.root)
    if args.json:
        print(json.dumps(result, ensure_ascii=True, indent=2))
    else:
        print(f"本机只读检查：{result['issues']} 项待处理。不是发布许可，不执行任何包内程序。")
        for entry in result["checks"]:
            label = "已查" if entry["ok"] else "待查"
            print(f"[{label}] {entry['check']}：{entry['detail']}")
        print(*result["manualReview"], sep="\n")
    return 1 if result["issues"] else 0


if __name__ == "__main__":
    sys.exit(main())
