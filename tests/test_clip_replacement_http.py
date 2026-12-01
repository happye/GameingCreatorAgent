import asyncio
import json
import re
import threading
from decimal import Decimal
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import pytest
from test_clip_replacement_jobs import replacements  # noqa: F401
from test_creation_jobs import service  # noqa: F401
from test_creation_reasoning_service import Transport

from gamingcreator.application.creation_proposals import EditingSnapshot, canonical, clip_rows
from gamingcreator.application.creation_replacement_proposals import validate_multi_replacement
from gamingcreator.application.pricing import DEEPSEEK_FLASH_20261004
from gamingcreator.ui.creation_reasoning_http import reasoning_post
from gamingcreator.ui.creation_reasoning_service import CreationReasoningService
from gamingcreator.ui.replacement_jobs import manifest_for_chain
from gamingcreator.ui.revision_jobs import load_chain, prepare_revision
from gamingcreator.ui.server import create_server


def test_candidate_range_head_and_no_worker(replacements):  # noqa: F811
    jobs, root, _ = replacements
    server = create_server("127.0.0.1", 0, jobs.repository)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    base = f"http://127.0.0.1:{server.server_port}"
    before = sorted(jobs.jobs.iterdir())
    try:
        with urlopen(base + "/creation") as response:
            scripts = re.findall(r'<script src="([^"]+)"', response.read().decode("utf-8"))
        assert "/assets/source-clock.js" in scripts
        for script in scripts:
            with urlopen(base + script) as response:
                assert response.status == 200
                assert response.headers["Content-Type"].startswith("text/javascript")
        route = f"/api/creation/jobs/{root}/candidates?planId=hook-first"
        with urlopen(base + route) as response:
            catalog = json.load(response)
        candidate = next(c for c in catalog["candidates"] if c["runId"] == "B")
        assert candidate["sourceName"] and not any(c in candidate["sourceName"] for c in "/\\")
        with urlopen(
            Request(base + candidate["previewUrl"], headers={"Range": "bytes=0-3"})
        ) as response:
            assert response.status == 206
            assert response.read() == b"sour"
        with urlopen(Request(base + candidate["previewUrl"], method="HEAD")) as response:
            assert response.status == 200
            assert response.read() == b""
        for url in (
            route + "&path=x",
            candidate["previewUrl"] + "&path=x",
            candidate["previewUrl"].replace(candidate["candidateId"], "0" * 64),
        ):
            with pytest.raises(HTTPError) as error:
                urlopen(base + url)
            error.value.close()
        assert before == sorted(jobs.jobs.iterdir())
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


@pytest.fixture
def scoped_replacement(replacements):  # noqa: F811
    jobs, root, _ = replacements
    chain = load_chain(jobs, root, "hook-first")
    saved = jobs.edit(root, chain.plan_id)
    transport = Transport(None)
    reasoning = CreationReasoningService(
        jobs, price_snapshot=DEEPSEEK_FLASH_20261004, transport=transport
    )
    request = {
        "action": "prepare_scoped_replacement",
        "jobId": root,
        "planId": chain.plan_id,
        "instruction": "换成另一段素材，保留当前长度",
        "targetClipId": saved["clips"][0]["clipId"],
    }
    return reasoning, transport, chain, request


def test_scoped_replacement_preserves_saved_timing(scoped_replacement):
    reasoning, transport, chain, request = scoped_replacement
    prepared = reasoning_post(reasoning, request)
    context = json.loads(prepared["payloadPreview"]["user"])
    assert context["allowedReplacementTargets"] == ["S1"]
    assert context["maxSelections"] == 1
    assert request["targetClipId"] not in prepared["payloadPreview"]["user"]
    record = reasoning._prepared(prepared["preparedHash"])
    assert record["targetClipId"] == request["targetClipId"]
    snapshot = reasoning._current(record)
    assert snapshot.fingerprint == prepared["snapshotFingerprint"]
    manifest, _ = manifest_for_chain(reasoning.jobs, chain)
    external = {c["candidateId"] for c in manifest["candidates"] if c["runId"] == "B"}
    candidate = next(
        c for c in snapshot.payload["replacementCandidates"] if c["candidateId"] in external
    )
    transport.content = {
        "schemaVersion": prepared["schemaVersion"],
        "kind": "replacement",
        "selections": [{"target": "S1", "candidate": candidate["alias"]}],
        "message": "保留镜头长度",
    }
    result = asyncio.run(
        reasoning.execute(
            prepared["preparedHash"],
            prepared["snapshotFingerprint"],
            Decimal(prepared["maxCostCny"]),
        )
    )
    assert result["status"] == "completed", result
    projected = reasoning_post(
        reasoning,
        {
            "action": "validate",
            "preparedHash": prepared["preparedHash"],
            "jobId": request["jobId"],
            "planId": chain.plan_id,
            "expectedParentReceiptSha256": chain.digest,
        },
    )
    assert projected["replacements"] == [
        {"targetClipId": request["targetClipId"], "candidateId": candidate["candidateId"]}
    ]
    assert projected["clips"][0]["runId"] == "B"
    editable = clip_rows(snapshot)
    clips = [{key: row[key] for key in editable[0]} for row in projected["clips"]]
    assert clips[1:] == editable[1:]
    assert clips[0]["endUs"] - clips[0]["startUs"] == editable[0]["endUs"] - editable[0]["startUs"]
    revised, _ = prepare_revision(
        reasoning.jobs,
        {
            "clips": clips,
            "replacements": projected["replacements"],
            "candidateManifestSha256": projected["candidateManifestSha256"],
        },
        chain,
    )
    clocks = ("outputStartFrame", "outputFrames")
    assert [tuple(row[k] for k in clocks) for row in revised["segments"]] == [
        tuple(row[k] for k in clocks) for row in chain.edl["segments"]
    ]


def test_scoped_replacement_rejects_invalid_selection(scoped_replacement):
    reasoning, transport, _, request = scoped_replacement
    with pytest.raises(ValueError, match="Invalid reasoning request fields"):
        reasoning_post(reasoning, request | {"clips": "unexpected"})
    with pytest.raises(ValueError, match="Selected clip"):
        reasoning_post(reasoning, request | {"targetClipId": "0" * 64})
    prepared = reasoning_post(reasoning, request)
    snapshot = reasoning._current(reasoning._prepared(prepared["preparedHash"]))
    payload = snapshot.payload
    candidate = payload["replacementCandidates"][0]
    selection = {"target": "S1", "candidate": candidate["alias"]}
    output = {"schemaVersion": prepared["schemaVersion"], "kind": "replacement", "message": "换镜"}
    with pytest.raises(ValueError, match="target is not allowed"):
        validate_multi_replacement(
            snapshot, output | {"selections": [selection | {"target": "S2"}]}
        )
    with pytest.raises(ValueError, match="selection count"):
        validate_multi_replacement(snapshot, output | {"selections": [selection, selection]})
    original = clip_rows(snapshot)[0]
    candidate["durationUs"] = original["endUs"] - original["startUs"] - 1
    with pytest.raises(ValueError, match="shorter"):
        validate_multi_replacement(
            EditingSnapshot(canonical(payload)), output | {"selections": [selection]}
        )
    assert not transport.calls
