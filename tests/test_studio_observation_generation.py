"""Exercise the production Studio workflow with a fake transport and synthetic authorization."""

import asyncio
import json
from pathlib import Path

import pytest
from fake_vision_transport import FakeVisionTransport
from test_static_observation_generation import (
    ACTORS_CONTENT,
    authorization_document,
    static_reply,
)
from test_static_observations import create_project

from gamingcreator.domain.errors import AppError
from gamingcreator.infrastructure.http_transport import TransportError
from gamingcreator.ui import studio_observation_generation as studio


@pytest.fixture
def generation(tmp_path: Path, monkeypatch):
    project, bundle = create_project(tmp_path)
    request = dict(
        project="project",
        run="run-1",
        collectionId="frame-100000",
        evidenceId=bundle.images[0].evidence_id,
    )

    def forbid():
        raise AssertionError("unexpected transport")

    monkeypatch.setattr(studio, "HttpxVisionTransport", forbid)

    def call(action, **fields):
        return asyncio.run(
            studio.studio_observation_generation(project, {**request, "action": action, **fields})
        )

    result = call("prepare")
    assert result["providerRequestsSent"] == 0
    assert result["sourceTimeUs"] == 100000
    assert not (project / "static-observations.sqlite3").exists()
    proposal_path = tmp_path / "quote.json"
    proposal_path.write_text(result["proposalJson"], encoding="utf-8")
    authorization = authorization_document(proposal_path)
    args = dict(
        proposalHash=result["proposalHash"],
        authorizationJson=json.dumps(authorization),
        confirmedMaxCny=authorization["maxCostCny"],
    )
    monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-test-only")
    return call, args


def test_static_quote_rejects_unconfirmed_changed_or_underspecified_send(generation, monkeypatch):
    call, args = generation
    for changes in (
        {"confirmed": False},
        {"confirmed": 1},
        {"proposalHash": "e" * 64},
        {"confirmedMaxCny": "1"},
        {"authorizationJson": "{}"},
        {"unexpected": True},
        {"collectionId": "other"},
    ):
        with pytest.raises(AppError):
            call("dispatch", **{**args, "confirmed": True, **changes})
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    with pytest.raises(AppError, match="密钥"):
        call("dispatch", confirmed=True, **args)
    assert call("resume", **args)["status"] == "nothing_to_resume"


@pytest.mark.parametrize("lost", [False, True])
def test_studio_dispatch_and_local_recovery_never_repeat_a_paid_send(generation, monkeypatch, lost):
    call, args = generation
    transport = FakeVisionTransport(
        [TransportError("provider.timeout", True) if lost else static_reply(ACTORS_CONTENT)]
    )
    with monkeypatch.context() as patch:
        patch.setattr(studio, "HttpxVisionTransport", lambda: transport)
        result = call("dispatch", confirmed=True, **args)
        assert len(transport.payloads) == 1
        assert result["unknownCost"] is lost
        if lost:
            assert result["knownCostCny"] is None
        else:
            assert result["published"]
        assert call("dispatch", confirmed=True, **args)["providerRequestsSent"] == 0
        assert len(transport.payloads) == 1
    monkeypatch.delenv("DEEPSEEK_API_KEY")
    recovered = call("resume", **args)
    assert recovered["providerRequestsSent"] == 0
    assert recovered["unknownCost"] is lost
    assert recovered["published"] is not lost
    assert recovered["reservationCny"] == result["reservationCny"]


@pytest.mark.parametrize("before_insert", [True, False])
def test_crash_before_publication_reserves_destination_for_original_attempt(
    tmp_path, monkeypatch, before_insert
):
    from test_static_observations import package_document

    from gamingcreator.infrastructure import static_generation_runtime
    from gamingcreator.ui.studio_static_observations import import_studio_observations

    project, bundle = create_project(tmp_path)
    transport = FakeVisionTransport([static_reply(ACTORS_CONTENT)])
    monkeypatch.setattr(studio, "HttpxVisionTransport", lambda: transport)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "synthetic-offline-test")

    def call(action, params):
        return asyncio.run(
            studio.studio_observation_generation(project, dict(params, action=action))
        )

    def frame(index):
        params = dict(
            project="project",
            run="run-1",
            collectionId="look-1",
            evidenceId=bundle.images[index].evidence_id,
        )
        quote = call("prepare", params)
        path = tmp_path / f"proposal-{index}.json"
        path.write_text(quote["proposalJson"], encoding="utf-8")
        auth = authorization_document(path, authorization_id=f"approved-{index}")
        return dict(
            params,
            proposalHash=quote["proposalHash"],
            authorizationJson=json.dumps(auth),
            confirmedMaxCny=auth["maxCostCny"],
        )

    def interrupted(*args):
        raise RuntimeError("interrupt before publication")

    original = frame(0)
    with monkeypatch.context() as patch:
        if before_insert:
            patch.setattr(
                static_generation_runtime.SqliteStaticGenerationLedger,
                "_insert_row_from_file",
                interrupted,
            )
        else:
            patch.setattr(static_generation_runtime, "_publish", interrupted)
        with pytest.raises(RuntimeError, match="interrupt before publication"):
            call("dispatch", dict(original, confirmed=True))
    assert len(transport.payloads) == int(not before_insert)
    with pytest.raises(AppError, match="未完成的单帧请求"):
        call("dispatch", dict(frame(1), confirmed=True))
    declaration = json.dumps(package_document(project, bundle))
    with pytest.raises(AppError, match="未完成的单帧请求"):
        asyncio.run(import_studio_observations(project, "run-1", "look-1", declaration))
    result = call("resume", original)
    assert result["providerRequestsSent"] == 0
    assert result["status"] == ("unknown" if before_insert else "published")
    assert len(transport.payloads) == int(not before_insert)
