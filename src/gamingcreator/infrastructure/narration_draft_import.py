"""Read the visible text of a local narration draft without saving the upload."""

import base64
import binascii
from io import BytesIO
from pathlib import Path
from xml.etree import ElementTree
from zipfile import BadZipFile, ZipFile

from gamingcreator.application.narration import MAX_NARRATION_CHARACTERS, validate_narration_text
from gamingcreator.application.providers import CancellationContext
from gamingcreator.domain.errors import AppError, ExitCode
from gamingcreator.infrastructure.rule_sources import MAX_BYTES, read_rule_source

UPLOAD_LIMIT = 4 * ((MAX_BYTES + 2) // 3) + 8192
_WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_MAX_DOCUMENT_XML = 4 * 1024 * 1024


def _docx_text(data: bytes) -> str:
    try:
        with ZipFile(BytesIO(data)) as archive, archive.open("word/document.xml") as document:
            xml = document.read(_MAX_DOCUMENT_XML + 1)
        if len(xml) > _MAX_DOCUMENT_XML:
            raise ValueError("Document XML exceeds the read limit.")
        decoded = xml.decode("utf-8-sig")
        if "<!DOCTYPE" in decoded.upper():
            raise ValueError("Document XML declares a DTD.")
        root = ElementTree.fromstring(decoded)
        body = root.find(_WORD + "body")
        if root.tag != _WORD + "document" or body is None:
            raise ValueError("No Word document body.")
        return "\n".join(
            "".join(node.text or "" for node in paragraph.iter(_WORD + "t"))
            for paragraph in body.iter(_WORD + "p")
        )
    except (
        BadZipFile,
        ElementTree.ParseError,
        KeyError,
        ValueError,
        RuntimeError,
        OSError,
    ) as error:
        raise AppError(
            "narration.draft_docx", "无法读取这个 DOCX 文件。", ExitCode.INPUT
        ) from error


async def read_narration_draft(repository: Path, filename: str, encoded: str) -> dict[str, object]:
    suffix = Path(filename).suffix.casefold()
    if suffix not in {".txt", ".md", ".docx", ".pdf"}:
        raise AppError(
            "narration.draft_type",
            "请选择 TXT、Markdown、Word（DOCX）或 PDF 文件。",
            ExitCode.INPUT,
        )
    try:
        data = base64.b64decode(encoded, validate=True)
    except (binascii.Error, ValueError) as error:
        raise AppError("narration.draft_file", "文件内容无效。", ExitCode.INPUT) from error
    if not data or len(data) > MAX_BYTES:
        raise AppError("narration.draft_size", "旁白稿为空或超过 10 MiB。", ExitCode.INPUT)
    if suffix == ".docx":
        text = _docx_text(data)
    else:
        source = await read_rule_source(
            filename,
            data,
            repository / ".cache/workspace/narration-import",
            CancellationContext("narration-draft-import", 120),
        )
        if suffix == ".pdf" and source.get("pagesRead") != source.get("pages"):
            raise AppError(
                "narration.draft_pages", "请将 PDF 拆成每份最多 10 页后再导入。", ExitCode.INPUT
            )
        text = str(source["text"])
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    if len(text) > MAX_NARRATION_CHARACTERS:
        raise AppError(
            "narration.draft_length", "旁白稿超过 10,000 字，请拆分后导入。", ExitCode.INPUT
        )
    try:
        validate_narration_text(text)
    except ValueError as error:
        raise AppError(
            "narration.draft_text", "文件没有可用的旁白文字。", ExitCode.INPUT
        ) from error
    return {"text": text, "requiresReview": suffix == ".pdf"}
