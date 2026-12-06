import asyncio
import json
from urllib.parse import urlencode

from test_inspection_http import get, stored_project, workspace
from test_sqlite_store import CONFIG

from gamingcreator.infrastructure.sqlite_store import SqliteTimelineStore


def _catalog(base, repository, project):
    query = urlencode({"project": project.relative_to(repository).as_posix()})
    status, _, raw = get(base, f"/api/runs?{query}")
    assert status == 200, raw
    return {row["id"]: row for row in json.loads(raw)["runs"]}


def _post(base, document, origin):
    headers = {"Content-Type": "application/json"}
    if origin is not None:
        headers["Origin"] = origin
    status, _, raw = get(
        base,
        "/api/studio/materials",
        data=json.dumps(document).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    return status, json.loads(raw)


def test_project_material_removal_groups_versions_and_preserves_existing_media(tmp_path):
    project, bundle = stored_project(tmp_path)
    other = tmp_path / "artifacts" / "other"

    async def add_version(target):
        store = await SqliteTimelineStore.open(target)
        try:
            await store.create_run("another-version", bundle.asset, CONFIG)
        finally:
            await store.close()

    asyncio.run(add_version(project))
    asyncio.run(add_version(other))
    source = bundle.asset.source_path
    original = source.read_bytes()
    database = project / "timeline.sqlite3"
    before = database.read_bytes()
    identity = {"sourceSha256": bundle.asset.sha256, "removed": True}
    request = {"project": project.relative_to(tmp_path).as_posix(), **identity}
    with workspace(tmp_path) as base:
        registered = _catalog(base, tmp_path, project)
        assert _post(base, request, None)[0] == 403
        assert _post(base, request, "https://outside.invalid")[0] == 403
        assert _post(base, {**request, "removed": 1}, base)[0] == 400
        assert _post(base, {**request, "sourceSha256": "b" * 64}, base)[0] == 400
        assert _post(base, request, base) == (200, identity)
        assert _post(base, request, base) == (200, identity)
        rows = _catalog(base, tmp_path, project)
        assert rows == {key: {**row, "removed": True} for key, row in registered.items()}
        assert not _catalog(base, tmp_path, other)["another-version"].get("removed")
        status, _, data = get(base, registered["run-1"]["videoUrl"])
        assert status == 200 and data == original
    with workspace(tmp_path) as base:
        assert all(row["removed"] for row in _catalog(base, tmp_path, project).values())
        assert _post(base, {**request, "removed": False}, base) == (
            200,
            {**identity, "removed": False},
        )
        assert _catalog(base, tmp_path, project) == registered
        marker = project / ".studio-removed-materials" / bundle.asset.sha256
        marker.write_bytes(b"unexpected contents")
        assert _post(base, {**request, "removed": False}, base)[0] == 409
        assert marker.read_bytes() == b"unexpected contents"
    assert database.read_bytes() == before
    assert source.read_bytes() == original
