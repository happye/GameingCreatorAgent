"""Read and write local creation files with a verified receipt."""

import hashlib
import json
from pathlib import Path
from typing import Any

from gamingcreator.infrastructure.local_paths import is_link, resolve_existing


def write_creation(
    output: Path, documents: dict[str, object], protected: tuple[Path, ...]
) -> dict[str, str]:
    target = resolve_existing(output)
    if is_link(output) or any(
        target == resolve_existing(path) or target.is_relative_to(resolve_existing(path))
        for path in protected
    ):
        raise ValueError("Output must be outside the input project and media paths.")
    # The explicit version directory must not exist, including on retries.
    target.mkdir(parents=True, exist_ok=False)
    digests: dict[str, str] = {}
    for name, document in documents.items():
        encoded = (json.dumps(document, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
        with (target / name).open("xb") as handle:
            handle.write(encoded)
        digests[name] = hashlib.sha256(encoded).hexdigest()
    with (target / "receipt.json").open("x", encoding="utf-8") as handle:
        json.dump({"schemaVersion": "creation-receipt-v1", "files": digests}, handle, indent=2)
    return {"output": str(target), "receipt": str(target / "receipt.json")}


def read_creation(directory: Path) -> tuple[dict[str, Any], dict[str, Any], str]:
    root = resolve_existing(directory)

    def read(name: str) -> bytes:
        path = directory / name
        if (
            is_link(path)
            or resolve_existing(path).parent != root
            or path.stat().st_size > 32_000_000
        ):
            raise ValueError("Invalid creation file path or size.")
        return path.read_bytes()

    receipt_bytes = read("receipt.json")
    receipt = json.loads(receipt_bytes)
    if receipt.get("schemaVersion") != "creation-receipt-v1" or set(receipt.get("files", {})) != {
        "plans.json",
        "edit-decision.json",
    }:
        raise ValueError("Creation needs a completed receipt with an explicitly selected EDL.")
    documents = {}
    for name in ("plans.json", "edit-decision.json"):
        data = read(name)
        if hashlib.sha256(data).hexdigest() != receipt["files"][name]:
            raise ValueError("Creation receipt hash mismatch.")
        document = json.loads(data)
        if not isinstance(document, dict):
            raise ValueError("Invalid creation document.")
        documents[name] = document
    return (
        documents["edit-decision.json"],
        documents["plans.json"],
        hashlib.sha256(receipt_bytes).hexdigest(),
    )
