import base64
import json
from io import BytesIO
from zipfile import ZipFile

from test_inspection_http import get, workspace

PATH = "/api/creation/narration-draft-import"


def post(base, filename, content, origin=None):
    return get(
        base,
        PATH,
        data=json.dumps({"filename": filename, "dataBase64": content}).encode(),
        headers={"Content-Type": "application/json", "Origin": origin or base},
    )


def test_import_formats_and_reject_invalid_uploads(tmp_path):
    word = BytesIO()
    with ZipFile(word, "w") as archive:
        archive.writestr(
            "word/document.xml",
            '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
            "<w:body><w:p><w:r><w:t>开场</w:t></w:r><w:r><w:t>旁白</w:t></w:r></w:p>"
            "<w:p><w:r><w:t>第二段</w:t></w:r></w:p></w:body></w:document>",
        )

    with workspace(tmp_path) as base:
        for name, raw, expected in (
            ("开场.TXT", "第一句\r\n第二句".encode(), "第一句\n第二句"),
            ("开场.md", "# 第一节\n\n正文".encode(), "# 第一节\n\n正文"),
            ("开场.docx", word.getvalue(), "开场旁白\n第二段"),
        ):
            status, _, body = post(base, name, base64.b64encode(raw).decode())
            assert status == 200, body
            assert json.loads(body) == {"text": expected, "requiresReview": False}

        assert post(base, "draft.txt", "aGVsbG8=", "http://other.invalid")[0] == 403
        assert post(base, "draft.doc", "aGVsbG8=")[0] == 400
        assert post(base, "draft.docx", "aGVsbG8=")[0] == 400
        assert post(base, "draft.txt", "!")[0] == 400
        assert post(base, "draft.txt", base64.b64encode(b"x" * 10001).decode())[0] == 400
