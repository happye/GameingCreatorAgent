import json
import time
import zipfile
from pathlib import Path
from uuid import uuid4

import pytest
from test_creation_publication import ROOT, finish, payload, rendered, service  # noqa: F401

from gamingcreator.infrastructure.ffmpeg_media import hash_file
from gamingcreator.ui import package_jobs
from gamingcreator.ui.creation_jobs import CreationJobs


@pytest.mark.parametrize("index", range(4))
def test_platform_package_real(rendered, monkeypatch, index):  # noqa: F811
    jobs, render = rendered
    pub_id = jobs.submit("publication", payload(jobs, render))["jobId"]
    assert finish(jobs, pub_id)["status"] == "completed"
    snap = jobs.publication(pub_id)
    profile = package_jobs.profiles()["profiles"][index]
    # Real transforms at modest test sizes preserve each preset aspect/orientation.
    for kind in ("video", "cover"):
        profile["Fields"][kind]["width"] //= 10
        profile["Fields"][kind]["height"] //= 10
        for key in ("width", "height"):
            profile["Fields"][kind][key] += profile["Fields"][kind][key] % 2
    original = package_jobs.encode

    async def encode(repository, *args):
        return await original(ROOT, *args)

    monkeypatch.setattr(package_jobs, "encode", encode)
    req = dict(
        requestId=uuid4().hex,
        publicationJobId=pub_id,
        expectedPublicationReceiptSha256=snap["publicationReceiptSha256"],
        profile=profile,
    )
    job = jobs.submit("package", req)["jobId"]
    result = finish(jobs, job)
    assert result["status"] == "completed", result
    package = result["package"]
    assert package["localChecks"] == "pass"
    assert package["publicationEligibility"] == "unverified"
    assert package["validation"]["platformRules"] == "unknown"
    preset_bytes = profile["Fields"]["limits"]["maxBytes"]
    # Presets fill only officially sourced limits (docs/references/platform-limits-sources.md).
    expected = "not_configured" if preset_bytes is None else "pass"
    assert package["validation"]["checks"]["maxBytes"] == expected
    assert package["validation"]["facts"]["frames"] == 4
    archive_path = jobs.package_file(job, "package.zip").path
    assert package["artifacts"]["package.zip"]["sizeBytes"] == archive_path.stat().st_size
    assert package["artifacts"]["package.zip"]["sha256"] == hash_file(archive_path)
    with zipfile.ZipFile(jobs.package_file(job, "package.zip").path) as archive:
        assert set(archive.namelist()) == set(package_jobs.FILES)
        assert not any(
            b"localPath" in archive.read(name) for name in ("platform.json", "validation.json")
        )
    assert jobs.submit("package", req)["jobId"] == job
    restarted = CreationJobs(jobs.repository)
    detail = restarted.package(job)
    assert detail.pop("douyinSingleFile", None) == (
        "single" if profile["Platform"] == "douyin" else None
    )
    assert detail == package
    assert not restarted.threads
    profile["Fields"]["limits"]["maxBytes"] = 1
    req["requestId"] = uuid4().hex
    limited = jobs.submit("package", req)["jobId"]
    assert finish(jobs, limited)["package"]["localChecks"] == "fail"
    assert jobs.package(job)["profile"]["Fields"]["limits"]["maxBytes"] == preset_bytes
    jobs.package_file(job, "title.txt").path.write_text("tampered")
    assert jobs.get(job)["status"] == "failed"


def test_platform_copy_controls_zip_preflight_and_reopen(rendered, monkeypatch):  # noqa: F811
    jobs, render = rendered
    pub_id = jobs.submit("publication", payload(jobs, render))["jobId"]
    assert finish(jobs, pub_id)["status"] == "completed"
    snapshot = jobs.publication(pub_id)
    profile = package_jobs.profiles()["profiles"][0]
    for kind in ("video", "cover"):
        profile["Fields"][kind].update(width=64, height=48)
    copy = {"title": "武道会专版", "description": "重点\r\n换镜", "tags": ["武道会", "版本,甲"]}
    profile["Fields"]["publicationCopy"] = copy
    profile["Fields"]["limits"].update(requiredTags=["武道会"], titleMaxChars=4, tagMaxCount=2)
    original = package_jobs.encode

    async def encode(repository, *args, **kwargs):
        return await original(ROOT, *args, **kwargs)

    monkeypatch.setattr(package_jobs, "encode", encode)
    request = {
        "requestId": uuid4().hex,
        "publicationJobId": pub_id,
        "expectedPublicationReceiptSha256": snapshot["publicationReceiptSha256"],
        "profile": profile,
    }
    job = jobs.submit("package", request)["jobId"]
    package = finish(jobs, job)["package"]
    assert package["validation"]["checks"]["requiredTags"] == "pass"
    assert package["validation"]["checks"]["titleMaxChars"] == "fail"
    assert package["downloadName"].startswith(copy["title"])
    assert jobs.submit("package", request)["jobId"] == job
    assert jobs.publication(pub_id) == snapshot
    reopened = CreationJobs(jobs.repository)
    archive_path = reopened.package_file(job, "package.zip").path
    with zipfile.ZipFile(archive_path) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    from gamingcreator.ui import publication_feedback

    assert files["title.txt"].decode() == copy["title"]
    scope = {
        "projectId": "artifacts/project",
        "publicationJobId": pub_id,
        "packageJobId": job,
        "packageVideoSha256": package["artifacts"]["video.mp4"]["sha256"],
    }
    publication_feedback.record(
        reopened,
        {
            **scope,
            "source": "test",
            "observedOn": "2026-12-14",
            "postUrl": None,
            "metrics": {"completionBps": 0, "ctrBps": None, "retention3sBps": None},
        },
    )
    (row,) = publication_feedback.compare(reopened, {**scope, "metric": "completionBps"})["rows"]
    assert row["title"] == copy["title"] != snapshot["title"]
    assert row["metrics"]["completionBps"] == 0 and row["choice"] is None
    assert files["description.txt"].decode() == copy["description"]
    assert json.loads(files["tags.json"]) == copy["tags"]
    with zipfile.ZipFile(archive_path, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, b"wrong title" if name == "title.txt" else data)
    receipt_path = archive_path.with_name("receipt.json")
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    receipt["files"]["package.zip"] = hash_file(archive_path)
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    status_path = reopened.directory(job) / "status.json"
    status = json.loads(status_path.read_text(encoding="utf-8"))
    status["resultReceiptSha256"] = hash_file(receipt_path)
    status_path.write_text(json.dumps(status), encoding="utf-8")
    error = reopened.get(job)["error"]
    assert error["code"] == "creation.artifact_invalid"


def test_platform_copy_allows_empty_description_and_tags_but_rejects_invalid_unicode():
    profile = package_jobs.profiles()["profiles"][0]
    copy = {"title": "专版", "description": "", "tags": []}
    profile["Fields"]["publicationCopy"] = copy
    assert package_jobs.validate_profile(profile) == profile
    copy["description"] = "\ud800"
    with pytest.raises(ValueError, match="平台发布文案包含无效字符"):
        package_jobs.validate_profile(profile)


@pytest.mark.parametrize("key", ["music", "effect"])
def test_test_only_music_blocks(key):
    from gamingcreator.application.package_validation import validate_package

    profile = package_jobs.profiles()["profiles"][0]
    facts = dict(
        width=1280,
        height=720,
        codec="h264",
        pixelFormat="yuv420p",
        frames=4,
        fps=dict(numerator=2, denominator=1),
        durationMs=2000,
        sizeBytes=200,
    )
    parent = dict(frames=4, fpsNumerator=2, fpsDenominator=1)
    parent[key] = {"licenseStatus": "test_only"}
    assert (
        validate_package(profile, facts, dict(title="x", description="y", tags=[]), parent)[
            "publicationEligibility"
        ]
        == "blocked"
    )


def test_real_audio_and_crop(tmp_path):
    import asyncio
    import subprocess

    from gamingcreator.infrastructure.publication_assets import extract_cover
    from gamingcreator.infrastructure.publication_package import encode

    source = tmp_path / "source.mp4"
    subprocess.run(
        [
            str(ROOT / ".tools/ffmpeg/bin/ffmpeg.exe"),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            "color=red:s=64x48:r=30000/1001:d=0.5",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=880:duration=0.5",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            str(source),
        ],
        check=True,
    )
    cover = tmp_path / "source.png"
    asyncio.run(extract_cover(ROOT, source, cover, 0, 64, 48))
    target = tmp_path / "output"
    target.mkdir()
    profile = package_jobs.profiles()["profiles"][1]
    for kind in ("video", "cover"):
        profile["Fields"][kind].update(width=48, height=64, fit="crop")
    facts = asyncio.run(encode(ROOT, source, cover, target, profile))
    assert facts["audioCodecs"] == ["aac"]
    assert facts["fps"] == dict(numerator=30000, denominator=1001)
    source_frames = subprocess.check_output(
        [
            str(ROOT / ".tools/ffmpeg/bin/ffprobe.exe"),
            "-v",
            "error",
            "-count_frames",
            "-select_streams",
            "v:0",
            "-show_entries",
            "stream=nb_read_frames",
            "-of",
            "csv=p=0",
            str(source),
        ]
    )
    assert facts["frames"] == int(source_frames)
    assert (facts["width"], facts["height"]) == (48, 64)


def test_profile_strict_validation():
    from gamingcreator.domain.platform_profile import validate_profile

    for change in ({"Source": dict(kind="official", label="x")}, {"extra": "path"}):
        with pytest.raises(ValueError):
            validate_profile({**package_jobs.profiles()["profiles"][0], **change})
    value = package_jobs.profiles()["profiles"][0]
    value["Fields"]["video"]["width"] = True
    with pytest.raises(ValueError):
        validate_profile(value)


def test_package_async_parent_boundary_and_failure(rendered, monkeypatch):  # noqa: F811
    import asyncio

    from gamingcreator.domain.errors import AppError

    jobs, render = rendered
    pub = jobs.submit("publication", payload(jobs, render))["jobId"]
    assert finish(jobs, pub)["status"] == "completed"
    req = dict(
        requestId=uuid4().hex,
        publicationJobId=pub,
        expectedPublicationReceiptSha256=jobs.publication(pub)["publicationReceiptSha256"],
        profile=package_jobs.profiles()["profiles"][0],
    )
    for changes in ({"expectedPublicationReceiptSha256": "0" * 64}, {"path": "outside"}):
        with pytest.raises((ValueError, AppError)):
            jobs.submit("package", {**req, **changes})
    original = jobs.verify
    calls = []

    async def source_check():
        return True

    def verify(directory, state):
        calls.append(asyncio.run(source_check()))
        return original(directory, state)

    monkeypatch.setattr(jobs, "verify", verify)

    async def broken(*args):
        raise ValueError("encoding failed")

    monkeypatch.setattr(package_jobs, "encode", broken)
    job = jobs.submit("package", req)["jobId"]
    assert finish(jobs, job)["status"] == "failed"
    assert calls
    assert not (jobs.directory(job) / "result/receipt.json").exists()


def test_a_free_watermark_survives_a_vertical_crop(tmp_path):
    import asyncio
    import subprocess
    from fractions import Fraction

    from gamingcreator.infrastructure.publication_package import encode

    ffmpeg = ROOT / ".tools/ffmpeg/bin/ffmpeg.exe"
    if not ffmpeg.is_file():
        pytest.skip("Pinned FFmpeg is unavailable")
    video, cover = tmp_path / "in.mp4", tmp_path / "cover.png"
    for args, out in (
        (
            [
                "-f",
                "lavfi",
                "-i",
                "color=black:s=320x180:r=10:d=1",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
            ],
            video,
        ),
        (["-f", "lavfi", "-i", "color=black:s=320x180", "-frames:v", "1"], cover),
    ):
        subprocess.run([str(ffmpeg), "-v", "error", "-y", *args, str(out)], check=True)
    profile = package_jobs.profiles()["profiles"][1]
    profile["Fields"]["video"].update(width=180, height=320, fit="crop")
    profile["Fields"]["cover"].update(width=180, height=320, fit="crop")
    target = tmp_path / "pkg"
    target.mkdir()
    asyncio.run(encode(ROOT, video, cover, target, profile, "GamingCreator Free", Fraction(1)))
    assert not (target / "watermark.ass").exists()
    frame = subprocess.run(
        [str(ffmpeg), "-v", "error", "-i", str(target / "video.mp4"), "-frames:v", "1"]
        + ["-f", "rawvideo", "-pix_fmt", "gray", "-"],
        capture_output=True,
        check=True,
    ).stdout
    top_right = max(frame[y * 180 + x] for y in range(30) for x in range(60, 180))
    bottom_left = max(frame[y * 180 + x] for y in range(200, 320) for x in range(90))
    assert top_right > 60 and bottom_left < 30


def test_free_package_watermark_matches_and_tamper_fails(service, monkeypatch):  # noqa: F811
    """Free render watermark is copied into the package receipt; tampering fails verify."""
    import subprocess

    from test_creation_jobs import request
    from test_creation_publication import FFMPEG

    from gamingcreator.infrastructure.publication_assets import extract_cover
    from gamingcreator.ui import creation_jobs as implementation
    from gamingcreator.ui import publication_jobs as publication

    if not FFMPEG.is_file():
        pytest.skip("Pinned FFmpeg is unavailable")

    old = implementation.execute_render_creation

    async def renderer(
        project,
        selection,
        output,
        tool,
        width,
        height,
        subtitle_mode="none",
        watermark=None,
        presentation=None,
    ):
        await old(
            project,
            selection,
            output,
            tool,
            width,
            height,
            subtitle_mode,
            watermark,
            presentation=presentation,
        )
        subprocess.run(
            [
                str(FFMPEG),
                "-v",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "color=red:s=64x48:r=2:d=1",
                "-f",
                "lavfi",
                "-i",
                "color=blue:s=64x48:r=2:d=1",
                "-filter_complex",
                "[0:v][1:v]concat=n=2:v=1:a=0[v]",
                "-map",
                "[v]",
                "-c:v",
                "libx264",
                str(output / "video.mp4"),
            ],
            check=True,
        )
        receipt = json.loads((output / "receipt.json").read_text(encoding="utf-8"))
        receipt.update(frames=4, fpsNumerator=2, fpsDenominator=1)
        receipt["files"]["video.mp4"] = hash_file(output / "video.mp4")
        (output / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")

    async def extract(repository, *args):
        await extract_cover(ROOT, *args)

    monkeypatch.setattr(implementation, "execute_render_creation", renderer)
    monkeypatch.setattr(publication, "extract_cover", extract)
    original_encode = package_jobs.encode

    async def encode(repository, *args):
        return await original_encode(ROOT, *args)

    monkeypatch.setattr(package_jobs, "encode", encode)

    service.select_plan("free")
    plan = finish(service, service.submit("plan", request())["jobId"])
    assert plan["status"] == "completed"
    render_id = service.submit(
        "render",
        {
            "requestId": "c" * 32,
            "planJobId": plan["jobId"],
            "planId": "chronological",
            "width": 64,
            "height": 48,
        },
    )["jobId"]
    render = finish(service, render_id)
    assert render["status"] == "completed"
    assert render["artifact"]["watermark"] == "GamingCreator Free"

    pub_id = service.submit("publication", payload(service, render_id))["jobId"]
    assert finish(service, pub_id)["status"] == "completed"
    snap = service.publication(pub_id)
    profile = package_jobs.profiles()["profiles"][0]
    for kind in ("video", "cover"):
        profile["Fields"][kind]["width"] //= 10
        profile["Fields"][kind]["height"] //= 10
        for key in ("width", "height"):
            profile["Fields"][kind][key] += profile["Fields"][kind][key] % 2
    req = dict(
        requestId=uuid4().hex,
        publicationJobId=pub_id,
        expectedPublicationReceiptSha256=snap["publicationReceiptSha256"],
        profile=profile,
    )
    job = service.submit("package", req)["jobId"]
    done = finish(service, job)
    assert done["status"] == "completed", done
    package = done["package"]
    assert package["watermark"] == "GamingCreator Free"

    directory = service.directory(job)
    receipt_path = directory / "result/receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert receipt.get("watermark") == "GamingCreator Free"
    receipt["watermark"] = "TAMPERED"
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    # Keep status digest in sync so verify reaches the watermark comparison.
    state = json.loads((directory / "status.json").read_text(encoding="utf-8"))
    state["resultReceiptSha256"] = hash_file(receipt_path)
    (directory / "status.json").write_text(json.dumps(state), encoding="utf-8")
    assert service.get(job)["status"] == "failed"

    # Page copy for Free packages.
    page = Path("src/gamingcreator/ui/static/creation.js").read_text(encoding="utf-8")
    assert "含 Free 水印" in page


def test_legacy_package_without_watermark_field_still_verifies(rendered, monkeypatch):  # noqa: F811
    """Old packages and founder renders both omit watermark (None == None)."""
    jobs, render = rendered
    pub_id = jobs.submit("publication", payload(jobs, render))["jobId"]
    assert finish(jobs, pub_id)["status"] == "completed"
    snap = jobs.publication(pub_id)
    profile = package_jobs.profiles()["profiles"][0]
    for kind in ("video", "cover"):
        profile["Fields"][kind]["width"] //= 10
        profile["Fields"][kind]["height"] //= 10
        for key in ("width", "height"):
            profile["Fields"][kind][key] += profile["Fields"][kind][key] % 2
    original = package_jobs.encode

    async def encode(repository, *args):
        return await original(ROOT, *args)

    monkeypatch.setattr(package_jobs, "encode", encode)
    project = jobs.get(pub_id)["projectId"]

    def enqueue(request_id):
        batch = jobs.package_batches.submit(
            dict(
                requestId=request_id,
                projectId=project,
                publicationJobId=pub_id,
                expectedPublicationReceiptSha256=snap["publicationReceiptSha256"],
                profiles=[profile],
            )
        )
        for _ in range(200):
            if batch["status"] not in {"pending", "running"}:
                break
            time.sleep(0.05)
            batch = jobs.package_batches.get(request_id, project)
        assert batch["status"] == "completed", batch
        return batch["items"][0]["jobId"]

    first = uuid4().hex
    job = enqueue(first)
    directory = jobs.directory(job)
    receipt_path = directory / "result/receipt.json"
    receipt = json.loads(receipt_path.read_text(encoding="utf-8"))
    assert "watermark" in receipt and receipt["watermark"] is None
    del receipt["watermark"]
    # Reconstruct the exact pre-audio-check shape, including its archived ZIP.
    receipt["schemaVersion"] = "creation-package-receipt-v1"
    target = directory / "result"
    legacy = json.loads((target / "validation.json").read_text())
    assert legacy["checks"].pop("audioCodecs") == "pass"
    jobs.save(target / "validation.json", legacy)
    with zipfile.ZipFile(target / "package.zip", "w", zipfile.ZIP_DEFLATED) as archive:
        for name in package_jobs.FILES:
            archive.write(target / name, name)
    for name in ("validation.json", "package.zip"):
        receipt["files"][name] = hash_file(target / name)
    receipt_path.write_text(json.dumps(receipt), encoding="utf-8")
    state = json.loads((directory / "status.json").read_text(encoding="utf-8"))
    state["resultReceiptSha256"] = hash_file(receipt_path)
    (directory / "status.json").write_text(json.dumps(state), encoding="utf-8")
    # Render receipt also has no watermark → missing package field still matches None.
    assert jobs.get(job)["status"] == "completed"
    restored = CreationJobs(jobs.repository).package(job)
    assert restored.get("watermark") is None
    assert restored["localChecks"] == "unknown"
    assert restored["validation"]["checks"]["audioCodecs"] == "unknown"
    assert legacy["localChecks"] == "pass"
    assert hash_file(target / "package.zip") == receipt["files"]["package.zip"]
    assert enqueue(first) == job
    new_id = enqueue(uuid4().hex)
    assert new_id != job
    assert jobs.package(new_id)["validation"]["checks"]["audioCodecs"] == "pass"
    assert enqueue(uuid4().hex) == new_id
    assert jobs.package(job)["localChecks"] == "unknown"
    assert hash_file(target / "package.zip") == receipt["files"]["package.zip"]
    catalog = CreationJobs(jobs.repository).packages(pub_id, state["projectId"])
    assert {row["jobId"] for row in catalog["jobs"]} == {job, new_id}


@pytest.mark.parametrize(("num", "den"), [(30, 1), (30_000, 1001)])
def test_joined_package_keeps_full_last_frame_and_parent_rate(tmp_path, num, den):
    import asyncio
    import json
    import subprocess
    from fractions import Fraction

    from gamingcreator.infrastructure.publication_assets import extract_cover
    from gamingcreator.infrastructure.publication_package import encode

    tools = ROOT / ".tools/ffmpeg/bin"
    source = tmp_path / "source.mp4"
    fps = Fraction(num, den)
    subprocess.run(
        [
            str(tools / "ffmpeg.exe"),
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc2=s=64x48:r={fps}:d=10",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=880:sample_rate=48000:duration=10",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            str(source),
        ],
        check=True,
    )
    cover = tmp_path / "source.png"
    asyncio.run(extract_cover(ROOT, source, cover, 0, 64, 48))
    target = tmp_path / "output"
    target.mkdir()
    profile = package_jobs.profiles()["profiles"][1]
    for kind in ("video", "cover"):
        profile["Fields"][kind].update(width=48, height=64, fit="pad")
    profile["Fields"]["variant"] = {
        "durationFrames": 123,
        "ranges": [
            {"startFrame": 0, "endFrame": 60},
            {"startFrame": 120, "endFrame": 153},
            {"startFrame": 187, "endFrame": 217},
        ],
    }
    facts = asyncio.run(
        encode(ROOT, source, cover, target, profile, duration=123 / fps, output_clock=(123, fps))
    )
    assert facts["frames"] == 123
    assert facts["fps"] == dict(numerator=num, denominator=den)
    assert facts["audioCodecs"] == ["aac"]
    stream = json.loads(
        subprocess.check_output(
            [
                str(tools / "ffprobe.exe"),
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=duration_ts,time_base",
                "-of",
                "json",
                str(target / "video.mp4"),
            ]
        )
    )["streams"][0]
    assert stream["duration_ts"] * Fraction(stream["time_base"]) == 123 / fps


@pytest.mark.parametrize(("num", "den"), [(30, 1), (30_000, 1001)])
def test_offset_package_keeps_both_selected_endpoint_frames(tmp_path, num, den):
    import asyncio
    import subprocess
    from fractions import Fraction

    from gamingcreator.infrastructure.publication_assets import extract_cover
    from gamingcreator.infrastructure.publication_package import encode

    ffmpeg = str(ROOT / ".tools/ffmpeg/bin/ffmpeg.exe")
    ffprobe = str(ROOT / ".tools/ffmpeg/bin/ffprobe.exe")
    fps = Fraction(num, den)
    source, cover, target = (tmp_path / name for name in ("source.mp4", "cover.png", "output"))
    target.mkdir()
    # Color both selected endpoints and their immediate outside neighbors.
    dots = ",".join(
        f"drawbox=x=0:y=0:w=iw:h=ih:color={color}:t=fill:enable='eq(n,{frame})'"
        for frame, color in ((6, "red"), (7, "lime"), (78, "blue"), (79, "yellow"))
    )
    subprocess.run(
        [
            ffmpeg,
            "-v",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=black:s=64x48:r={fps}",
            "-f",
            "lavfi",
            "-i",
            f"sine=f=880:r=48000:d={float(137 / fps):.12f}",
            "-frames:v",
            "137",
            "-vf",
            dots,
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-movie_timescale",
            "48000",
            str(source),
        ],
        check=True,
    )
    initial_source = hash_file(source)
    asyncio.run(extract_cover(ROOT, source, cover, 0, 64, 48))
    profile = package_jobs.profiles()["profiles"][1]
    for kind in ("video", "cover"):
        profile["Fields"][kind].update(width=64, height=48, fit="pad")
    profile["Fields"]["variant"] = {"startFrame": 7, "durationFrames": 72}
    facts = asyncio.run(
        encode(ROOT, source, cover, target, profile, duration=72 / fps, output_clock=(72, fps))
    )
    encoded = target / "video.mp4"
    assert facts["frames"] == 72
    assert facts["fps"] == {"numerator": num, "denominator": den}
    assert facts["codec"] == "h264" and facts["audioCodecs"] == ["aac"]
    (stream,) = json.loads(
        subprocess.check_output(
            [
                ffprobe,
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=duration_ts,time_base",
                "-of",
                "json",
                str(encoded),
            ]
        )
    )["streams"]
    assert stream["duration_ts"] * Fraction(stream["time_base"]) == 72 / fps
    pixels = subprocess.check_output(
        [
            ffmpeg,
            "-v",
            "error",
            "-i",
            str(encoded),
            "-map",
            "0:v:0",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-",
        ]
    )
    stride = 64 * 48 * 3
    center = (64 * 24 + 32) * 3
    assert len(pixels) == stride * 72
    colors = [pixels[i + center : i + center + 3] for i in range(0, len(pixels), stride)]
    assert colors[0][1] > 230 and max(colors[0][0], colors[0][2]) < 20
    assert colors[-1][2] > 230 and max(colors[-1][0], colors[-1][1]) < 20
    assert all(max(pixel) < 10 for pixel in colors[1:-1])
    assert hash_file(source) == initial_source


@pytest.mark.parametrize("tracks", [[], ["mp3"], ["aac", "aac"], None, "aac"])
def test_package_requires_one_aac_track_for_mixed_parent(tracks):
    profile = package_jobs.profiles()["profiles"][0]
    facts = dict(
        width=1280,
        height=720,
        codec="h264",
        pixelFormat="yuv420p",
        frames=4,
        fps=dict(numerator=2, denominator=1),
        durationMs=2000,
        sizeBytes=200,
        audioCodecs=tracks,
    )
    parent = dict(frames=4, fpsNumerator=2, fpsDenominator=1, audioMix={})
    validation = package_jobs.validate_package(
        profile, facts, dict(title="x", description="y", tags=[]), parent
    )
    assert validation["checks"]["audioCodecs"] == "fail"
    assert validation["localChecks"] == "fail"
    assert validation["platformRules"] == "unknown"


def test_package_dropped_audio_is_measured_and_blocked_after_restart(rendered, monkeypatch):  # noqa: F811
    import subprocess

    from gamingcreator.infrastructure.sandbox_publisher import SandboxPublisher

    jobs, render = rendered
    parent = jobs.submit("publication", payload(jobs, render))["jobId"]
    assert finish(jobs, parent)["status"] == "completed"
    publication = jobs.publication(parent)
    profile = package_jobs.profiles()["profiles"][0]
    for key in ("video", "cover"):
        profile["Fields"][key].update(width=64, height=48)
    original = package_jobs.encode

    async def dropped(repository, video, cover, target, *args, **kwargs):
        silent = target.parent / "without-audio.mp4"
        subprocess.run(
            [
                str(ROOT / ".tools/ffmpeg/bin/ffmpeg.exe"),
                "-v",
                "error",
                "-i",
                str(video),
                "-an",
                "-c:v",
                "copy",
                str(silent),
            ],
            check=True,
        )
        return await original(ROOT, silent, cover, target, *args, **kwargs)

    monkeypatch.setattr(package_jobs, "encode", dropped)
    job = jobs.submit(
        "package",
        dict(
            requestId=uuid4().hex,
            publicationJobId=parent,
            expectedPublicationReceiptSha256=publication["publicationReceiptSha256"],
            profile=profile,
        ),
    )["jobId"]
    assert finish(jobs, job)["status"] == "completed"
    restored = CreationJobs(jobs.repository).package(job)
    assert restored["localChecks"] == "fail"
    assert restored["validation"]["facts"]["audioCodecs"] == []
    assert restored["validation"]["checks"]["audioCodecs"] == "fail"
    with zipfile.ZipFile(jobs.package_file(job, "package.zip").path) as archive:
        assert json.loads(archive.read("validation.json")) == restored["validation"]
    publisher = SandboxPublisher(jobs.repository)
    with pytest.raises(ValueError, match="本地检查未通过"):
        publisher.submit(job, restored, "sandbox")
    assert publisher.history(job) == []
