"""Opt-in Linux development voice. No model discovery, downloads or user-supplied paths."""

import hashlib
import json
import os
import sys
from pathlib import Path

from gamingcreator.application.narration import LocalVoice
from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.app_paths import scripts_directory
from gamingcreator.infrastructure.local_files import read_bounded
from gamingcreator.infrastructure.local_paths import is_link
from gamingcreator.infrastructure.media_process import MediaOutputLimit, run_media_process

NAME = "zh_CN-huayan-medium"
ENGINE = "piper-local-v1"
VOICE = LocalVoice(f"piper:{NAME}", "Piper Huayan · 中文（仅内部试听，授权未知）", "zh-CN", ENGINE)
FILES = {
    NAME + ".onnx": (
        63_201_294,
        "9929917bf8cabb26fd528ea44d3a6699c11e87317a14765312420be230be0f3d",
    ),
    NAME + ".onnx.json": (4822, "d521dc45504a8ccc99e325822b35946dd701840bfb07e3dbb31a40929ed6a82b"),
    "MODEL_CARD": (276, "25d7d8f7a03e9382e629c5c4f074176e7ca84e08be12a873022e91fcac98c2c7"),
}
PIN = {
    "version": "1.9.1",
    "onnxruntime": "1.32.0",
    "phonemeType": "espeak",
    "runtimeSha256": "d9a808be1ab2ce19bba124104ce5d5168f1f5aa745d25bb81388a2827c534772",
    "modelSha256": FILES[NAME + ".onnx"][1],
    "configSha256": FILES[NAME + ".onnx.json"][1],
    "modelCardSha256": FILES["MODEL_CARD"][1],
}
_UNAVAILABLE = (
    "未就绪：请核对项目内固定版本的 Piper 运行环境、音色和模型卡。不会下载或切换到付费服务。"
)


def _sha(path: Path) -> bytes:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").digest()


def _safe(path: Path) -> None:
    if any(is_link(item) for item in (*reversed(path.parents), path)):
        raise ValueError(_UNAVAILABLE)


def _runtime_digest(packages: Path) -> str:
    # Hash only the importable tree. The isolated worker ignores .pth and cached bytecode.
    aggregate = hashlib.sha256()
    for path in sorted(packages.rglob("*")):
        relative = path.relative_to(packages)
        if is_link(path):
            raise ValueError(_UNAVAILABLE)
        if "__pycache__" in relative.parts or relative.parts[0].endswith(".dist-info"):
            continue
        if not path.is_dir():
            if not path.is_file():
                raise ValueError(_UNAVAILABLE)
            aggregate.update(relative.as_posix().encode() + b"\0")
            aggregate.update(_sha(path))
    return aggregate.hexdigest()


def installation(repository: Path) -> tuple[Path, Path, Path]:
    runtime = repository / ".tools/piper/venv"
    interpreter = runtime / "bin/python"
    packages = runtime / "lib/python3.13/site-packages"
    models = repository / ".cache/models/piper" / NAME
    if sys.platform != "linux" or sys.version_info[:2] != (3, 13):
        raise ValueError(_UNAVAILABLE)
    try:
        for item in (interpreter, packages, models):
            _safe(item)
        if (
            not interpreter.is_file()
            or not os.access(interpreter, os.X_OK)
            or _sha(interpreter) != _sha(Path(sys.executable))
        ):
            raise ValueError(_UNAVAILABLE)
        for package, version in (("piper_tts", "1.9.1"), ("onnxruntime", "1.32.0")):
            metadata = packages / f"{package}-{version}.dist-info/METADATA"
            _safe(metadata)
            if (
                not metadata.is_file()
                or f"Version: {version}".encode() not in read_bounded(metadata, 65536).splitlines()
            ):
                raise ValueError("Piper 或 ONNX Runtime 版本不匹配，请核对离线环境。")
        for name, (size, digest) in FILES.items():
            file = models / name
            if (
                is_link(file)
                or not file.is_file()
                or file.stat().st_size != size
                or _sha(file).hex() != digest
            ):
                raise ValueError("Piper 音色、配置或模型卡缺失、链接异常或校验不符。")
        if _runtime_digest(packages) != PIN["runtimeSha256"]:
            raise ValueError("Piper 隔离运行库与已核对版本不符。")
        helper = scripts_directory() / "piper-narration.py"
        if not helper.is_file() or is_link(helper):
            raise ValueError("Piper 合成助手缺失或不是普通文件。")
    except OSError as exc:
        raise ValueError(_UNAVAILABLE) from exc
    # Never start a process from the optional tree: even an identical executable
    # there could pick up a different stdlib via its adjacent pyvenv.cfg.
    return Path(sys.executable), packages, models / (NAME + ".onnx")


def configured(repository: Path) -> bool:
    if sys.platform != "linux":
        return False
    # Keep the historical non-Windows response when no pilot is provisioned.
    # A partial setup, however, gets a specific repairable diagnostic.
    profiles = (repository / ".tools/piper", repository / ".cache/models/piper" / NAME)
    if not any(is_link(path) or path.exists() for path in profiles):
        return False
    try:
        installation(repository)
    except ValueError as error:
        raise AppError("narration.piper_unavailable", str(error), ExitCode.ENVIRONMENT) from error
    return True


async def synthesize(
    repository: Path, parts: list[str], wav: Path, context: CancellationContext
) -> list[int]:
    context.check_cancelled()
    interpreter, packages, model = installation(repository)
    helper = scripts_directory() / "piper-narration.py"
    try:
        result = await run_media_process(
            [
                str(interpreter),
                "-I",
                "-B",
                "-S",
                "-X",
                f"pycache_prefix={wav.parent / 'cache'}",
                str(helper),
                str(packages),
                str(model),
                str(wav),
            ],
            context,
            input_data=json.dumps(parts, ensure_ascii=False).encode("utf-8"),
            output_limit=MediaOutputLimit(wav, 256 * 1024 * 1024),
            max_stdout_bytes=150000,
            max_stderr_bytes=65536,
        )
    except AppError as exc:
        if exc.code != "input.media_decode":
            raise
        raise AppError(
            "narration.piper_failed",
            "本机 Piper 合成失败，请核对离线运行环境和稿件分句。未使用付费服务。",
            ExitCode.ENVIRONMENT,
        ) from exc
    offsets = json.loads(result.stdout)
    if (
        not isinstance(offsets, list)
        or len(offsets) != len(parts)
        or any(type(n) is not int for n in offsets)
    ):
        raise ValueError("Invalid Piper PCM offsets.")
    return offsets
