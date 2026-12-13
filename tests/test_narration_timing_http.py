import json
from urllib.parse import urlencode

import pytest
from test_inspection_http import get, workspace
from test_narration_jobs import Engine, done

from gamingcreator.infrastructure import sapi_narration
from gamingcreator.ui.creation_jobs import CreationJobs


def test_http_narration_timing_reads_only_the_verified_project_asset(tmp_path, monkeypatch):
    project_id = "artifacts/project"
    other_project_id = "artifacts/other"
    for identity in (project_id, other_project_id):
        project = tmp_path / identity
        project.mkdir(parents=True)
        (project / "timeline.sqlite3").touch()

    engine = Engine()
    monkeypatch.setattr(sapi_narration, "_invoke", engine.invoke)
    monkeypatch.setattr(
        sapi_narration, "_HELPER", tmp_path / "voice-host/scripts/sapi-narration.ps1"
    )

    async def with_timing(mode, request_path, context):
        response = await engine.invoke(mode, request_path, context)
        if mode == "synthesize":
            request = json.loads(request_path.read_text(encoding="utf-8"))
            assert request["captionParts"] == ["开场。", "收尾。"]
            return b'{"chunkEndBytes":[13230,26460]}'
        return response

    jobs = CreationJobs(tmp_path)
    legacy = done(jobs, "旧旁白。")
    monkeypatch.setattr(sapi_narration, "_invoke", with_timing)
    state = done(jobs, "开场。收尾。")
    jobs.close()
    asset = state["narrationAsset"]
    job_url = f"/api/creation/jobs/{state['jobId']}"
    path = job_url + "/narration-timing?"
    receipt = asset["receiptSha256"]
    query = urlencode({"project": project_id, "receipt": receipt})
    directory = jobs.directory(state["jobId"])
    tracked_paths = [directory / "status.json", directory / "result/receipt.json"]
    original = [file.read_bytes() for file in tracked_paths]

    with workspace(tmp_path) as base:
        status, _, body = get(base, path + query)
        assert status == 200, body
        assert json.loads(body) == {
            "assetJobId": state["jobId"],
            "receiptSha256": receipt,
            "projectId": project_id,
            "sampleCount": 13230,
            "sampleRate": 22050,
            "spans": [
                {"startSample": 0, "endSample": 6615, "text": "开场。"},
                {"startSample": 6615, "endSample": 13230, "text": "收尾。"},
            ],
        }
        assert json.loads(get(base, job_url)[2])["narrationAsset"] == asset

        legacy_receipt = legacy["narrationAsset"]["receiptSha256"]
        legacy_path = f"/api/creation/jobs/{legacy['jobId']}/narration-timing?"
        legacy_query = urlencode({"project": project_id, "receipt": legacy_receipt})
        status, _, body = get(base, legacy_path + legacy_query)
        assert status == 200, body
        assert json.loads(body)["spans"] == []

        for project, digest in (
            (other_project_id, receipt),
            (project_id, legacy_receipt),
            (project_id, "invalid"),
        ):
            bad_query = urlencode({"project": project, "receipt": digest})
            assert get(base, path + bad_query)[0] == 400
        assert get(base, path + query + "&receipt=" + receipt)[0] == 400
        assert get(base, path + urlencode({"project": project_id}))[0] == 400
        (directory / "result/narration.wav").write_bytes(b"invalid wav")
        assert get(base, path + query)[0] == 400

    assert [file.read_bytes() for file in tracked_paths] == original
    assert engine.synthesized == 2


@pytest.mark.parametrize("hidden", ["source", "import"])
def test_script_first_rechecks_removed_footage_before_new_plan(tmp_path, hidden):
    from gamingcreator.domain.errors import AppError
    from gamingcreator.infrastructure.studio_materials import set_import_removed, set_source_removed

    project = tmp_path / "artifacts/project"
    project.mkdir(parents=True)
    (project / "timeline.sqlite3").touch()
    run, digest = "a" * 32, "b" * 64
    if hidden == "source":
        set_source_removed(project, digest, True)
    else:
        set_import_removed(project, "d" * 32, run, True)
    jobs = CreationJobs(tmp_path)
    try:
        with pytest.raises(AppError, match="已移除素材"):
            jobs.submit_manual_plan(
                {
                    "requestId": "c" * 32,
                    "projectId": "artifacts/project",
                    "game": "游戏",
                    "clips": [
                        {"runId": run, "sourceSha256": digest, "startUs": 0, "endUs": 1000000}
                    ],
                }
            )
        assert not (jobs.root / ("c" * 32 + ".json")).exists()
    finally:
        jobs.close()
