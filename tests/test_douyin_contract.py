"""No account, sender or credential; all wire bodies below are synthetic."""

import json
from dataclasses import replace
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest
from f_mixed_sources import http_json
from test_creation_publication import rendered, service  # noqa: F401
from test_enterprise import PROJECT, TEAM, make_package
from test_inspection_http import workspace

from gamingcreator.application.douyin_contract import (
    Binding,
    acknowledge,
    create_attempt,
    single_policy,
    upload_attempt,
)
from gamingcreator.infrastructure.ffmpeg_media import hash_file
from gamingcreator.ui.creation_jobs import CreationJobs
from gamingcreator.ui.douyin_preview import package_binding

BINDING = Binding(
    PROJECT,
    "a" * 32,
    "b" * 64,
    "c" * 64,
    "d" * 64,
    1000,
    90,
    30,
    1,
    "e" * 64,
    "f" * 64,
    "1" * 64,
    "2" * 64,
    1,
)
UPLOAD = upload_attempt(BINDING, "3" * 32)
VIDEO = "@fixture-upload/+="
ITEM = "@fixture-submission/+="


def _body(data, code=0, echoed=0, sub=0):
    return json.dumps(
        {
            "data": {"error_code": code, **data},
            "extra": {"error_code": echoed, "sub_error_code": sub},
        }
    ).encode()


FIRST = _body({"video": {"video_id": VIDEO}})
SECOND = _body({"item_id": ITEM, "video_id": "other", "video_status": 5})
UPLOADED = acknowledge(UPLOAD, UPLOAD, 200, FIRST)
CREATE = create_attempt(BINDING, "4" * 32, UPLOADED)


@pytest.mark.parametrize(
    "size, policy",
    [
        (0, "invalid"),
        (-1, "invalid"),
        (True, "invalid"),
        (30.0, "invalid"),
        ("30", "invalid"),
        (50_000_000, "single"),
        (50_000_001, "single_recommend_chunked"),
        (300_000_000, "single_recommend_chunked"),
        (300_000_001, "single_unsupported"),
    ],
)
def test_decimal_mp4_size_not_zip_or_parent_duration(size, policy):
    assert single_policy(size, 27000, 30, 1) == policy
    assert single_policy(1234, 27001, 30, 1) == "reject_duration"
    assert single_policy(1234, 26974, 30000, 1001) == "reject_duration"
    assert single_policy(1234, 26973, 30000, 1001) == "single"


@pytest.mark.parametrize(
    "request_body",
    [
        None,
        b"",
        b"{",
        b"[]",
        b"1",
        b"\xff",
        b"[" * 1500,
        b" " * 1_048_577,
        FIRST.replace(b'"data"', b'"data":{},"data"'),
        FIRST.replace(b'"video_id"', b'"n":1e9999,"video_id"'),
        FIRST.replace(b'"video_id"', b'"n":NaN,"video_id"'),
        FIRST.replace(b'"data"', b'"simulation":true,"data"'),
        _body({"video": {"video_id": VIDEO}, "item_id": ITEM}),
        _body({}, code=100, echoed=101),
        _body({"video": {"video_id": VIDEO}}, code=2, echoed=2),
        _body({"item_id": ITEM}, code=2, echoed=2),
        _body({"item_id": ITEM}, code=False),
        _body({"item_id": ITEM}, echoed=0.0),
        _body({"item_id": ITEM}, sub=3),
    ],
)
def test_contradictory_or_missing_responses_are_not_success_or_safe_rejections(request_body):
    for attempt in (UPLOAD, CREATE):
        result = acknowledge(attempt, attempt, 200, request_body)
        assert result.outcome == "outcome_unknown" and result.remote_id is None
        assert result.visibility == "unverified" and result.offline_only


@pytest.mark.parametrize(
    "identifier", [None, 0, True, {}, [], "", " ", "a\nb", "a\x00b", "1" * 4097]
)
def test_never_coerce_opaque_ids(identifier):
    for attempt, data in [
        (UPLOAD, {"video": {"video_id": identifier}}),
        (CREATE, {"item_id": identifier}),
    ]:
        assert acknowledge(attempt, attempt, 200, _body(data)).outcome == "outcome_unknown"


def test_explicit_stages_unique_attempts_no_public_status_or_automatic_advance():
    assert UPLOADED.outcome == "uploaded" and UPLOADED.remote_id == VIDEO
    assert CREATE.upload_video_id == VIDEO
    assert CREATE.describe()["fieldNames"] == ["video_id", "text", "private_status"]
    assert UPLOAD.describe()["fieldNames"] == ["video"]
    assert VIDEO not in str(CREATE.describe())
    for attempt, valid, wrong in [(UPLOAD, FIRST, SECOND), (CREATE, SECOND, FIRST)]:
        assert acknowledge(attempt, attempt, 200, wrong).outcome == "outcome_unknown"
        assert acknowledge(attempt, attempt, 200, _body({}, 2190005, 2190005)).outcome == "rejected"
        for status in (302, 201, 200.0, "200", None):
            assert acknowledge(attempt, attempt, status, valid).outcome == "outcome_unknown"
    submitted = acknowledge(CREATE, CREATE, 200, SECOND)
    assert submitted.outcome == "submitted" and submitted.remote_id == ITEM
    assert submitted.visibility == "unverified" and submitted.offline_only
    assert submitted.visibility_query == "unavailable"
    lost = acknowledge(CREATE, CREATE, None, None)
    assert acknowledge(CREATE, CREATE, 200, SECOND, lost) == submitted
    with pytest.raises(ValueError):
        other = replace(CREATE, dispatch_attempt="7" * 32)
        acknowledge(other, other, 200, SECOND, lost)
    assert acknowledge(CREATE, CREATE, 200, SECOND, submitted) is submitted
    assert acknowledge(CREATE, CREATE, None, None, submitted) is submitted
    with pytest.raises(ValueError):
        acknowledge(CREATE, CREATE, 200, _body({"item_id": "different"}), submitted)
    with pytest.raises(ValueError):
        create_attempt(BINDING, UPLOAD.dispatch_attempt, UPLOADED)
    with pytest.raises(ValueError):
        create_attempt(BINDING, "6" * 32, submitted)
    with pytest.raises(ValueError):
        replace(submitted, outcome="published")
    with pytest.raises(ValueError):
        acknowledge(CREATE, UPLOAD, 200, SECOND)
    with pytest.raises(ValueError):
        acknowledge(CREATE, replace(CREATE, dispatch_attempt="6" * 32), 200, SECOND)


@pytest.mark.parametrize("key", list(Binding.__annotations__))
def test_attempt_binding_change_blocks_both_stages(key):
    value = getattr(BINDING, key)
    other = replace(BINDING, **{key: value + 1 if type(value) is int else "8" * len(value)})
    with pytest.raises(ValueError):
        acknowledge(UPLOAD, replace(UPLOAD, binding=other), 200, FIRST)
    with pytest.raises(ValueError):
        create_attempt(other, "5" * 32, UPLOADED)


def test_only_verified_approved_douyin_derivative_can_enter_offline_contract(
    rendered,  # noqa: F811
    monkeypatch,
):
    jobs, render = rendered
    package = make_package(jobs, render, monkeypatch, "代号Atom 抖音版", index=1)
    team_options = {"app_binding": "1" * 64, "account_binding": "2" * 64, "private_status": 1}

    def snapshot(token):
        return package_binding(jobs, PROJECT, package, token, **team_options)

    def current():
        return jobs.package_review_context(PROJECT, package)["reviewToken"]

    with pytest.raises(ValueError, match="审核"):
        snapshot(current())
    jobs.set_team(PROJECT, TEAM, "老板")
    jobs.review(package, "小编", "submit", "")
    pending = current()
    with pytest.raises(ValueError, match="审核"):
        snapshot(pending)
    jobs.review(package, "审核员", "approve", "")
    with pytest.raises(ValueError, match="变化"):
        snapshot(pending)
    approved = current()
    paths = jobs.directory(package) / "result"
    video = paths / "video.mp4"
    derivative = snapshot(approved)
    assert derivative.video_bytes == video.stat().st_size
    assert derivative.video_sha256 == hash_file(video)
    assert derivative.video_sha256 != hash_file(jobs.directory(render) / "result/video.mp4")
    assert derivative.archive_sha256 == hash_file(paths / "package.zip")
    assert derivative.video_bytes != (paths / "package.zip").stat().st_size
    assert current() == approved
    with pytest.raises(ValueError):
        package_binding(jobs, "another", package, approved, **team_options)
    saved = video.read_bytes()
    video.write_bytes(saved + b"x")
    with pytest.raises(ValueError):
        snapshot(approved)
    video.write_bytes(saved)
    assert snapshot(approved) == derivative
    jobs.review(package, "小编", "submit", "重审")
    with pytest.raises(ValueError, match="变化"):
        snapshot(approved)
    assert not (jobs.repository / ".cache/workspace/publishing").exists()


@pytest.mark.parametrize(
    "platform,size,measured,frames,num,den,policy",
    [
        ("douyin", 50_000_000, 50_000_000, 27000, 30, 1, "single"),
        ("douyin", 50_000_001, 50_000_001, 27000, 30, 1, "single_recommend_chunked"),
        ("douyin", 300_000_000, 300_000_000, 2, 30, 1, "single_recommend_chunked"),
        ("douyin", 300_000_001, 300_000_001, 2, 30, 1, "single_unsupported"),
        ("douyin", 1200, 1200, 27001, 30, 1, "reject_duration"),
        ("douyin", 1200, 1200, 26974, 30000, 1001, "reject_duration"),
        ("douyin", 1200, 1200, 26973, 30000, 1001, "single"),
        ("douyin", 50_000_000, 1200, 2, 30, 1, "invalid"),
        ("bilibili", 300_000_001, 300_000_001, 27001, 30, 1, None),
    ],
)
def test_package_snapshot_previews_only_douyin_derivative(
    platform, size, measured, frames, num, den, policy
):
    package = {
        "profile": {"Platform": platform},
        "localChecks": "pass",
        "publicationEligibility": "unverified",
        "artifacts": {"video.mp4": {"sizeBytes": size}, "package.zip": {"sizeBytes": 500_000_000}},
        "validation": {
            "facts": {
                "sizeBytes": measured,
                "frames": frames,
                "fps": {"numerator": num, "denominator": den},
            }
        },
    }
    job = {"kind": "package", "status": "completed", "package": package}
    result = CreationJobs.package(SimpleNamespace(get=lambda _: job), "a" * 32)
    assert result.get("douyinSingleFile") == policy
    assert "douyinSingleFile" not in package
    assert (
        result.get("localChecks") == "pass" and result.get("publicationEligibility") == "unverified"
    )


@pytest.mark.browser
def test_studio_shows_offline_file_check_on_real_douyin_package(rendered, monkeypatch):  # noqa: F811
    pw = pytest.importorskip("playwright.sync_api")
    jobs, render = rendered
    package = make_package(jobs, render, monkeypatch, "工作台抖音测试", index=1)
    saved = jobs.directory(package) / "result"
    paths = [*saved.iterdir(), jobs.directory(package) / "status.json"]
    originals = {p: hash_file(p) for p in paths}
    with workspace(jobs.repository) as base, pw.sync_playwright() as runtime:
        data = http_json(base, f"/api/creation/jobs/{package}/package")
        assert data["douyinSingleFile"] == "single"
        assert data["artifacts"]["video.mp4"]["sizeBytes"] == (saved / "video.mp4").stat().st_size
        assert "douyinSingleFile" not in data["validation"]
        rejected = []
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page(accept_downloads=True)

        def local_read_only(route):
            request = route.request
            if request.url.startswith(base + "/") and request.method in {"GET", "HEAD"}:
                return route.continue_()
            rejected.append((request.method, request.url))
            return route.abort()

        try:
            page.route("**/*", local_read_only)
            page.goto(f"{base}/studio?" + urlencode({"project": PROJECT, "job": package}))
            page.get_by_role("tab", name="发布", exact=True).click()
            check = page.locator('[aria-label="抖音本机整文件检查"]')
            pw.expect(check).to_have_text(
                "抖音本机整文件检查：这个视频的大小和时长符合本机整文件条件。 没有上传，不代表具备投稿资格。"
            )
            with page.expect_download() as download:
                page.get_by_role("link", name="只下载视频", exact=True).click()
            assert hash_file(download.value.path()) == originals[saved / "video.mp4"]
            assert not rejected
        finally:
            browser.close()
    assert {p: hash_file(p) for p in paths} == originals
    assert not (jobs.repository / ".cache/workspace/publishing").exists()
