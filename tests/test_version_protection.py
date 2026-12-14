"""Version protection belongs to each saved branch, including non-Studio edits."""

# ruff: noqa: F811

import pytest
from test_creation_jobs import finish, service  # noqa: F401
from test_creation_revision_jobs import payload, revisions  # noqa: F401

from gamingcreator.ui.creation_jobs import CreationJobs


def _unchanged(jobs, parent, token):
    value = payload(jobs, parent, token)
    value["clips"] = [
        {
            "clipId": row["clipId"],
            "startUs": row["startUs"],
            "endUs": row["endUs"],
            "speed": row.get("speed", {"numerator": 1, "denominator": 1}),
        }
        for row in jobs.edit(parent, "hook-first")["clips"]
    ]
    return value


def _save(jobs, request):
    child = jobs.submit("revision", request)["jobId"]
    assert finish(jobs, child)["status"] == "completed"
    return child


def test_inherit_protection_after_restart_and_explicit_unlock(revisions):
    jobs, root, _ = revisions
    assert "versionProtection" not in jobs.edit(root, "hook-first")
    flags = ["first", "order"]
    parent = _save(jobs, {**_unchanged(jobs, root, "b"), "versionProtection": flags})
    jobs = CreationJobs(jobs.repository)
    value = _unchanged(jobs, parent, "c")
    value["clips"][1]["speed"]["denominator"] = 2
    child = _save(jobs, value)
    assert jobs.edit(child, "hook-first")["versionProtection"] == flags
    conflict = _unchanged(jobs, child, "d")
    conflict["clips"].reverse()
    with pytest.raises(ValueError, match="首镜"):
        jobs.submit("revision", conflict)
    with pytest.raises(ValueError, match="顺序"):
        jobs.submit("revision", {**conflict, "versionProtection": ["order"]})
    unlocked = _save(jobs, {**conflict, "versionProtection": []})
    assert jobs.edit(unlocked, "hook-first")["versionProtection"] == []
    assert jobs.edit(child, "hook-first")["versionProtection"] == flags


def test_protect_hidden_caption_and_reject_invalid_choices(revisions):
    jobs, root, _ = revisions
    value = _unchanged(jobs, root, "b")
    for invalid in (None, "first", ["first", "first"], ["other"], [{}]):
        with pytest.raises(ValueError, match="版本保护"):
            jobs.submit("revision", {**value, "versionProtection": invalid})
    for missing in ("voice", "layers", "captions"):
        with pytest.raises(ValueError, match="原版本"):
            jobs.submit("revision", {**value, "versionProtection": [missing]})
    value["subtitleOverrides"] = [{"clipId": value["clips"][0]["clipId"], "text": ""}]
    child = _save(jobs, value)
    protected = _save(jobs, {**_unchanged(jobs, child, "c"), "versionProtection": ["captions"]})
    with pytest.raises(ValueError, match="字幕"):
        jobs.submit("revision", {**_unchanged(jobs, protected, "d"), "subtitleOverrides": []})


def test_named_shot_stays_locked_through_reopen_but_can_shift_with_the_timeline(revisions):
    jobs, root, _ = revisions
    source = _unchanged(jobs, root, "b")
    assert len(source["clips"]) == 3
    middle = source["clips"][1]["clipId"]
    flags = ["clip:" + middle]
    parent = _save(jobs, {**source, "versionProtection": flags})
    value = _unchanged(jobs, parent, "c")
    value["clips"][0]["speed"]["denominator"] = 2
    child = _save(jobs, value)
    jobs = CreationJobs(jobs.repository)
    saved = jobs.edit(child, "hook-first")
    assert saved["versionProtection"] == flags
    assert saved["clips"][1]["clipId"] == middle
    assert (
        saved["clips"][1]["outputStartFrame"]
        > jobs.edit(parent, "hook-first")["clips"][1]["outputStartFrame"]
    )
    change = _unchanged(jobs, child, "d")
    change["clips"][1]["speed"]["denominator"] = 2
    with pytest.raises(ValueError, match="第 2 镜受保护"):
        jobs.submit("revision", change)
    unlocked = _save(jobs, {**change, "versionProtection": []})
    assert jobs.edit(unlocked, "hook-first")["versionProtection"] == []
    assert jobs.edit(child, "hook-first")["versionProtection"] == flags


@pytest.mark.parametrize("change", ["delete", "move", "trim", "left", "right"])
def test_shot_guard_checks_position_source_trim_and_both_transition_edges(revisions, change):
    jobs, root, _ = revisions
    request = _unchanged(jobs, root, "b")
    rows = request["clips"]
    request["versionProtection"] = ["clip:" + rows[1]["clipId"]]
    if change == "delete":
        del rows[1]
    elif change == "move":
        rows[1], rows[2] = rows[2], rows[1]
    elif change == "trim":
        rows[1]["startUs"] += 100_000
    else:
        for row in rows:
            row["transitionIn"] = {"type": "cut", "frames": 0}
        rows[1 if change == "left" else 2]["transitionIn"] = {"type": "crossfade", "frames": 2}
    with pytest.raises(ValueError, match="第 2 镜受保护"):
        jobs.submit("revision", request)


def test_shot_guard_requires_a_known_stable_parent_identity(revisions):
    jobs, root, _ = revisions
    value = _unchanged(jobs, root, "b")
    for flag in ("clip:1", "clip:" + "A" * 64, "clip:" + "0" * 64):
        with pytest.raises(ValueError, match="版本保护"):
            jobs.submit("revision", {**value, "versionProtection": [flag]})
