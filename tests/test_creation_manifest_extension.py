"""An imported source extends only the verified parent candidate set."""

from copy import deepcopy

import pytest

from gamingcreator.application.creation_insertions import REVISION_SCHEMA_V5
from gamingcreator.application.creation_manifest_extension import extension_parent
from gamingcreator.application.creation_replacements import (
    REVISION_SCHEMA_V4,
    candidate_manifest_sha,
)


@pytest.fixture
def manifests():
    old = {
        "schemaVersion": "creation-candidates-v1",
        "rootReceiptSha256": "a" * 64,
        "projectId": "artifacts/project",
        "allowedRunIds": ["root-run"],
        "runFingerprints": {"root-run": "b" * 64},
        "candidates": [{"runId": "root-run", "candidateId": "old-candidate", "startUs": 10}],
    }
    new = deepcopy(old)
    new["allowedRunIds"].append("source-run")
    new["runFingerprints"]["source-run"] = "c" * 64
    new["candidates"].append({"runId": "source-run", "candidateId": "new-candidate", "startUs": 20})
    return old, new


@pytest.mark.parametrize("schema", ["edit-decision-v1", REVISION_SCHEMA_V4, REVISION_SCHEMA_V5])
def test_extension_projects_parent_without_modifying_saved_data(manifests, schema):
    old, new = manifests
    parent = {"schemaVersion": schema, "segments": [{"runId": "root-run"}]}
    if schema != "edit-decision-v1":
        parent["candidateManifestSha256"] = candidate_manifest_sha(old)
    before = deepcopy(parent)
    projected = extension_parent(parent, old, new)
    assert parent == before and projected is not parent
    assert projected["segments"] == before["segments"]
    expected = None if schema == "edit-decision-v1" else candidate_manifest_sha(new)
    assert projected.get("candidateManifestSha256") == expected


@pytest.mark.parametrize(
    "field", ["projectId", "rootReceiptSha256", "root candidate", "root fingerprint", "extra run"]
)
def test_extension_rejects_rewritten_sources_and_additional_runs(manifests, field):
    old, new = manifests
    if field == "root candidate":
        new["candidates"][0]["startUs"] += 1
    elif field == "root fingerprint":
        new["runFingerprints"]["root-run"] = "d" * 64
    elif field == "extra run":
        new["allowedRunIds"].append("third-run")
        new["runFingerprints"]["third-run"] = "d" * 64
    else:
        new[field] = "different"
    parent = {
        "schemaVersion": REVISION_SCHEMA_V4,
        "candidateManifestSha256": candidate_manifest_sha(old),
    }
    with pytest.raises(ValueError, match="Candidate manifest extension"):
        extension_parent(parent, old, new)


def test_extension_rejects_manifest_unrelated_to_parent(manifests):
    old, new = manifests
    parent = {"schemaVersion": REVISION_SCHEMA_V4, "candidateManifestSha256": "d" * 64}
    with pytest.raises(ValueError, match="another parent"):
        extension_parent(parent, old, new)
