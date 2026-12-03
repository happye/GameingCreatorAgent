"""Verify an explicit extension to the candidate set of a saved edit."""

from typing import Any

from gamingcreator.application.creation_insertions import REVISION_SCHEMA_V5
from gamingcreator.application.creation_replacements import (
    REVISION_SCHEMA_V4,
    candidate_manifest_sha,
)


def extension_parent(
    edl: dict[str, Any], old_manifest: dict[str, Any], new_manifest: dict[str, Any]
) -> dict[str, Any]:
    """Project a verified parent onto the manifest for one new source run.

    Both manifests are built from verified timelines by the caller. The saved EDL and
    its receipt remain untouched, and the projection only goes to the revision builder.
    """
    old_ids, new_ids = old_manifest["allowedRunIds"], new_manifest["allowedRunIds"]
    old_runs, new_runs = set(old_ids), set(new_ids)
    fingerprints = new_manifest["runFingerprints"]
    rows = new_manifest["candidates"]
    root = old_manifest["rootReceiptSha256"]
    if (
        new_manifest.get("schemaVersion") != "creation-candidates-v1"
        or edl.get("rootReceiptSha256", root) != root
        or not old_runs
        or not old_runs < new_runs
        or len(new_runs - old_runs) != 1
        or old_ids != sorted(old_runs)
        or new_ids != sorted(new_runs)
        or fingerprints.keys() != new_runs
        or any(row["runId"] not in new_runs for row in rows)
    ):
        raise ValueError("Candidate manifest extension must add exactly one verified source.")
    prior = {
        **new_manifest,
        "allowedRunIds": old_ids,
        "runFingerprints": {run: fingerprints[run] for run in old_ids},
        "candidates": [row for row in rows if row["runId"] in old_runs],
    }
    old_sha = candidate_manifest_sha(old_manifest)
    if candidate_manifest_sha(prior) != old_sha:
        raise ValueError("Candidate manifest extension changed the original candidates.")
    if edl.get("schemaVersion") not in (REVISION_SCHEMA_V4, REVISION_SCHEMA_V5):
        if "candidateManifestSha256" in edl:
            raise ValueError("Unexpected candidate manifest on an ordinary parent.")
        return dict(edl)
    if edl.get("candidateManifestSha256") != old_sha:
        raise ValueError("Candidate manifest extension belongs to another parent.")
    return {**edl, "candidateManifestSha256": candidate_manifest_sha(new_manifest)}
