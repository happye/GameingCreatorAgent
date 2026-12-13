"""Studio reads saved, verified static collections in original source time."""

import asyncio
import json
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from test_static_observations import (
    collection_artifact,
    create_project,
    default_observations,
    package_document,
    write_json,
)

from gamingcreator.domain.errors import AppError
from gamingcreator.domain.media import MediaPreprocessingResult
from gamingcreator.infrastructure.static_observation_store import (
    STORE_FILE_NAME,
    SqliteStaticObservationStore,
)
from gamingcreator.ui import studio_static_observations as studio


def _save(
    project: Path, bundle: MediaPreprocessingResult, *, collection_id: str = "look-1"
) -> None:
    observations = default_observations(bundle) + [
        {"localObservationId": "obs-2", "evidenceId": bundle.images[1].evidence_id, "actors": []}
    ]
    package = package_document(
        project, bundle, collection_id=collection_id, observations=observations
    )
    del package["pipelineHash"]  # This optional field was absent in older imports.
    package["provenance"] = {
        "sourceNote": str(bundle.asset.source_path),
        "sourcePayloadVersion": "fixture-source-v1",
        "sourcePayloadSha256": "c" * 64,
    }
    package_path = project.parent / f"{collection_id}.json"
    write_json(package_path, package)
    artifact = collection_artifact(project, package_path)
    with closing(SqliteStaticObservationStore.open(project, read_only=False)) as store:
        assert store.publish(artifact) == "created"


def test_missing_store_is_an_empty_read_without_creating_files(tmp_path: Path) -> None:
    project, _ = create_project(tmp_path)
    result = asyncio.run(studio.studio_static_observations(project, "run-1", 100_000, 500_000))
    assert result == {
        "runId": "run-1",
        "mediaId": "media-1",
        "startUs": 100_000,
        "endUs": 500_000,
        "collections": [],
        "truncated": False,
    }
    assert list(project.glob(f"{STORE_FILE_NAME}*")) == []


@pytest.mark.parametrize("start,end", [(-1, 1), (100_000, 100_000), (0, 2_000_001), (False, 1)])
def test_range_must_be_a_valid_exact_source_interval(tmp_path: Path, start: int, end: int) -> None:
    project, _ = create_project(tmp_path)
    with pytest.raises(AppError, match="原片时钟范围"):
        asyncio.run(studio.studio_static_observations(project, "run-1", start, end))


def test_old_collection_keeps_identity_and_exact_half_open_range(tmp_path: Path) -> None:
    project, bundle = create_project(tmp_path)
    _save(project, bundle)
    result = asyncio.run(studio.studio_static_observations(project, "run-1", 100_000, 500_000))
    (collection,) = result["collections"]
    assert collection["collectionId"] == "look-1"
    assert collection["model"] is None
    assert collection["provenance"] == {
        "sourcePayloadVersion": "fixture-source-v1",
        "sourcePayloadSha256": "c" * 64,
    }
    (observation,) = collection["observations"]
    assert observation["observationId"].startswith("static-")
    assert observation["evidenceId"] == bundle.images[0].evidence_id
    assert observation["sourceTimeUs"] == 100_000
    (actor,) = observation["actors"]
    assert actor["actorId"] == "actor-a"
    assert {attribute["kind"] for attribute in actor["attributes"]} == {
        "hair_color",
        "clothing_color",
        "clothing_shape",
        "held_shape",
        "held_class",
    }
    assert "source.fixture" not in json.dumps(result)
    assert "frame-0.png" not in json.dumps(result)
    excluded = asyncio.run(studio.studio_static_observations(project, "run-1", 100_001, 500_000))
    assert excluded["collections"] == []


def test_run_scope_and_current_source_integrity(tmp_path: Path) -> None:
    project, bundle = create_project(tmp_path)
    _save(project, bundle)
    create_project(tmp_path, "run-2")
    result = asyncio.run(studio.studio_static_observations(project, "run-2", 0, 500_000))
    assert result["collections"] == []
    bundle.asset.source_path.write_bytes(b"replacement source")
    with pytest.raises(AppError) as caught:
        asyncio.run(studio.studio_static_observations(project, "run-1", 0, 500_000))
    assert caught.value.code == "storage.integrity"


def test_changed_evidence_bytes_are_refused(tmp_path: Path) -> None:
    project, bundle = create_project(tmp_path)
    _save(project, bundle)
    bundle.images[0].path.write_bytes(b"replacement frame")
    with pytest.raises(AppError) as caught:
        asyncio.run(studio.studio_static_observations(project, "run-1", 0, 500_000))
    assert caught.value.code == "storage.integrity"


@pytest.mark.parametrize(
    "column,value", [("source_time_us", 900_000), ("evidence_id", "run-2:wrong")]
)
def test_drifted_projection_cannot_hide_selected_observations(
    tmp_path: Path, column: str, value: str | int
) -> None:
    project, bundle = create_project(tmp_path)
    _save(project, bundle)
    with closing(sqlite3.connect(project / STORE_FILE_NAME)) as connection, connection:
        connection.execute(
            f"UPDATE static_observations SET {column}=? WHERE local_observation_id='obs-1'",
            (value,),
        )
    with pytest.raises(AppError) as caught:
        asyncio.run(studio.studio_static_observations(project, "run-1", 0, 200_000))
    assert caught.value.code == "static.integrity"
    with pytest.raises(AppError) as repeated:
        asyncio.run(
            studio.import_studio_observations(
                project, "run-1", "look-1", (tmp_path / "look-1.json").read_text(encoding="utf-8")
            )
        )
    assert repeated.value.code == "static.integrity"


def test_deleted_projection_cannot_hide_a_frame_in_signed_package(tmp_path: Path) -> None:
    project, bundle = create_project(tmp_path)
    _save(project, bundle)
    with closing(sqlite3.connect(project / STORE_FILE_NAME)) as connection, connection:
        connection.execute("DELETE FROM static_observations WHERE local_observation_id='obs-1'")
    with pytest.raises(AppError) as caught:
        asyncio.run(studio.studio_static_observations(project, "run-1", 0, 200_000))
    assert caught.value.code == "static.integrity"


def test_large_results_keep_verified_prefix_and_signal_truncation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    project, bundle = create_project(tmp_path)
    _save(project, bundle)
    monkeypatch.setattr(studio, "_RESPONSE_OBSERVATIONS", 1)
    result = asyncio.run(studio.studio_static_observations(project, "run-1", 0, 600_000))
    assert result["truncated"] is True
    (collection,) = result["collections"]
    (observation,) = collection["observations"]
    assert observation["sourceTimeUs"] == 100_000


def test_import_http_rechecks_identity_is_idempotent_and_refreshes_selection(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import threading
    from http.client import HTTPConnection

    from gamingcreator.ui.server import create_server

    project, bundle = create_project(tmp_path)
    package = package_document(project, bundle)
    declaration = json.dumps(package)
    body = {
        "project": "project",
        "run": "run-1",
        "collectionId": "look-1",
        "declaration": declaration,
    }
    server = create_server("127.0.0.1", 0, tmp_path)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def send(data, origin=True, path="/api/studio/import-observations"):
        headers = {"Content-Type": "application/json"}
        if origin:
            headers["Origin"] = f"http://127.0.0.1:{server.server_port}"
        with closing(HTTPConnection("127.0.0.1", server.server_port, timeout=5)) as client:
            client.request("POST", path, json.dumps(data), headers)
            response = client.getresponse()
            return response.status, json.loads(response.read())

    try:
        assert send(body, False)[0] == 403
        assert send(dict(body, collectionId="elsewhere"))[0] == 400
        assert send(dict(body, declaration='{"runId":"run-1",' + declaration[1:]))[0] == 400
        assert not (project / STORE_FILE_NAME).exists()
        status, result = send(dict(body, declaration=declaration + " " * 70000))
        assert status == 200, result
        assert result["status"] == "created" and result["observationCount"] == len(
            package["observations"]
        )
        assert "sourcePath" not in result and "provenance" not in result
        assert send(body)[1]["status"] == "unchanged"
        status, matches = send(
            {
                "project": "project",
                "run": "run-1",
                "collectionId": "look-1",
                "collectionSha256": result["collectionSha256"],
                "conditions": [{"partGroup": "head", "kind": "hair_color", "value": "black"}],
            },
            path="/api/studio/search-observations",
        )
        assert status == 200 and matches["matches"][0]["sourceTimeUs"] == 100_000
        monkeypatch.setattr(studio, "_RESPONSE_OBSERVATIONS", 1)
        _save(project, bundle, collection_id="look-2")
        query = {
            "project": "project",
            "run": "run-1",
            "collectionId": "look-1",
            "collectionSha256": result["collectionSha256"],
            "conditions": [{"partGroup": "head", "kind": "hair_color", "value": "black"}],
            "allCollections": True,
        }
        path = "/api/studio/search-observations"
        status, first = send(query, path=path)
        assert status == 200 and first["matchCount"] == 2 and first["hasNext"]
        assert first["matches"][0]["collectionId"] == "look-1"
        status, last = send(dict(query, page=2), path=path)
        assert status == 200 and last["page"] == 2 and not last["hasNext"]
        assert first["snapshot"] == last["snapshot"]
        (hit,) = last["matches"]
        assert (
            hit["collectionId"] == "look-2"
            and hit["collectionSha256"] != result["collectionSha256"]
        )
        assert hit["actorId"] == "actor-a" and hit["sourceTimeUs"] == 100_000
        assert hit["evidenceId"] == bundle.images[0].evidence_id
        for fields in ({"page": True}, {"page": 0}, {"page": 3}, {"allCollections": "false"}):
            assert send(dict(query, **fields), path=path)[0] == 400
        stored = asyncio.run(studio.studio_static_observations(project, "run-1", 100000, 500000))
        assert stored["collections"][0]["collectionSha256"] == result["collectionSha256"]
        bundle.asset.source_path.write_bytes(b"replaced")
        assert send(body)[1]["code"] == "storage.integrity"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(5)


def test_search_uses_verified_whole_collection_and_rejects_stale_or_invalid_filters(
    tmp_path: Path,
) -> None:
    from copy import deepcopy

    project, bundle = create_project(tmp_path)
    observations = default_observations(bundle)
    second = deepcopy(observations[0])
    second.update(localObservationId="obs-2", evidenceId=bundle.images[1].evidence_id)
    observations.append(second)
    package = package_document(project, bundle, observations=observations)
    receipt = asyncio.run(
        studio.import_studio_observations(project, "run-1", "look-1", json.dumps(package))
    )
    sha = receipt["collectionSha256"]
    conditions = [
        dict(partGroup="head", kind="hair_color", value="black"),
        dict(partGroup="torso", kind="clothing_color", value="red"),
    ]

    def search(filters, digest=sha):
        return asyncio.run(
            studio.search_studio_observations(project, "run-1", "look-1", digest, filters)
        )

    result = search(conditions)
    assert result["matchCount"] == 2
    assert [hit["evidenceId"] for hit in result["matches"]] == [
        image.evidence_id for image in bundle.images
    ]
    assert set(result["matches"][0]) == {"evidenceId", "actorId", "sourceTimeUs"}
    assert search([dict(conditions[0], value="white")])["matches"] == []
    with pytest.raises(AppError, match="集合已变化"):
        search(conditions, "b" * 64)
    with pytest.raises(AppError, match="静态画面条件"):
        search([dict(conditions[0], kind="action")])


def test_all_collections_never_combines_different_actors_or_frames(tmp_path: Path) -> None:
    project, bundle = create_project(tmp_path)
    conditions = [
        dict(partGroup="head", kind="hair_color", value="black"),
        dict(partGroup="torso", kind="clothing_color", value="red"),
    ]

    def actor(name, condition):
        attribute = dict(condition, partId=condition["partGroup"], status="observed")
        return {"actorId": name, "attributes": [attribute]}

    for index, actors in enumerate(
        [[actor("a", conditions[0]), actor("b", conditions[1])], [actor("a", conditions[1])]]
    ):
        name = f"look-{index}"
        observation = {
            "localObservationId": "obs-1",
            "evidenceId": bundle.images[index].evidence_id,
            "actors": actors,
        }
        package = package_document(project, bundle, collection_id=name, observations=[observation])
        receipt = asyncio.run(
            studio.import_studio_observations(project, "run-1", name, json.dumps(package))
        )

    def search(digest):
        return asyncio.run(
            studio.search_studio_observations(
                project, "run-1", "look-1", digest, conditions, all_collections=True
            )
        )

    assert search(receipt["collectionSha256"])["matches"] == []
    with pytest.raises(AppError, match="集合已变化"):
        search("b" * 64)
