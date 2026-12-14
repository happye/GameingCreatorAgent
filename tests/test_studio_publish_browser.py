"""Studio Deliver workspace: video → edit copy → cover frame → save → platform package.

Real static server; the creation APIs are answered by the test so no media is processed.
"""

import hashlib
import io
import json
import re
import threading
import zipfile

import pytest
from test_creation_jobs import service  # noqa: F401

from gamingcreator.domain.platform_profile import validate_profile
from gamingcreator.infrastructure.platform_preset_loader import load_platform_profiles
from gamingcreator.ui.creation_jobs import CreationJobs
from gamingcreator.ui.media import MediaResource
from gamingcreator.ui.server import create_server

RENDER, PUB, PKG = "a" * 32, "b" * 32, "c" * 32
DIGEST = "d" * 64
PUB_NEXT = "e" * 32
PUB_RECEIPTS = {PUB: "e" * 64, PUB_NEXT: "f" * 64}


def test_publish_copy_cover_and_package(service, monkeypatch):  # noqa: F811
    playwright = pytest.importorskip("playwright.sync_api")
    import gamingcreator.ui.server as server_module

    async def runs(project):
        return {"runs": []}

    monkeypatch.setattr(server_module, "project_runs_payload", runs)
    draft = {
        "publicationJobId": None,
        "publicationReceiptSha256": None,
        "renderJobId": RENDER,
        "expectedRenderReceiptSha256": DIGEST,
        "coverFrame": 0,
        "title": "游戏 · 目标",
        "description": "目标",
        "campaignNotes": "先核对音乐授权和话题",
        "campaignRules": {
            "schemaVersion": "campaign-submission-rules-v1",
            "fields": {
                "orientation": {"value": "vertical", "line": 1, "text": "旧版条款须竖屏"},
                "minDurationSeconds": {"value": 8, "line": 2, "text": "至少8秒"},
                "requiredTopics": [{"value": "游戏", "line": 3, "text": "带标签游戏"}],
            },
        },
        "tags": ["游戏", "玩法展示"],
        "frames": 300,
        "fps": {"numerator": 30, "denominator": 1},
        "width": 1280,
        "height": 720,
        "videoUrl": f"/api/creation/jobs/{RENDER}/video",
    }
    posted = {}
    publications = {}
    pending_copy = []
    pending_packages = []
    copy_result = {
        "status": "completed",
        "copy": {
            "title": "新手必看：三分钟看懂玩法",
            "description": "00:00 开场",
            "tags": ["游戏", "玩法展示"],
        },
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as package:
        package.writestr("video.mp4", b"fixture-video")
        package.writestr("description.txt", "发布文案")
    package_bytes = buffer.getvalue()
    package_path = service.repository / "fixture-package.zip"
    package_path.write_bytes(package_bytes)

    def package_file(self, job_id, name):
        assert job_id == PKG and name == "package.zip"
        return MediaResource(
            package_path, hashlib.sha256(package_bytes).hexdigest(), "application/zip"
        )

    monkeypatch.setattr(CreationJobs, "package_file", package_file)

    def answer(route):
        request = route.request
        path = request.url.split("://", 1)[1].split("/", 1)[1]
        path = "/" + path.split("?", 1)[0]
        if path == f"/api/creation/jobs/{PKG}/package-files/package.zip":
            posted.setdefault("zip_requests", []).append(request.method)
            return route.continue_()
        if path == "/api/creation/package-export":
            posted["local_export"] = request.post_data_json
            return route.fulfill(
                json={
                    "filename": "bilibili-package.zip",
                    "path": str(exported_path),
                    "directory": str(exported_path.parent),
                }
            )
        if path == "/api/creation/jobs":
            jobs = [
                {
                    "jobId": RENDER,
                    "kind": "render",
                    "status": "completed",
                    "createdAt": "2026-11-03T10:00:00Z",
                }
            ]
            jobs.extend(
                {"jobId": job_id, "kind": "publication", "status": "completed"}
                for job_id in publications
            )
            return route.fulfill(json={"jobs": jobs})
        if path == "/api/creation/reasoning/config":
            return route.fulfill(json={"available": True})
        if path == "/api/creation/reasoning":
            body = json.loads(request.post_data)
            posted.setdefault("reasoning", []).append(body["action"])
            if body["action"] == "prepare_copy":
                budget = {"eligible": True, "monthSpentCny": "0", "monthCapCny": "30"}
                budget |= {"videoSpentCny": "0", "videoCapCny": "1", "ceilingCny": "0.02"}
                return route.fulfill(
                    json={
                        "preparedHash": "c" * 64,
                        "snapshotFingerprint": "d" * 64,
                        "maxCostCny": "2.016384",
                        "budget": budget,
                    }
                )
            if body["action"] == "execute_budget":
                pending_copy.append(route)
                return None
            return route.fulfill(json=copy_result)
        if path == "/api/creation/platform-profiles":
            if "tried_profiles" not in posted:
                posted["tried_profiles"] = True
                return route.fulfill(status=503, json={"message": "fixture failure"})
            return route.fulfill(json={"profiles": load_platform_profiles()})
        if path == "/api/creation/publications":
            if posted.pop("reject_publication", False):
                return route.fulfill(status=400, json={"message": "测试：保存暂时失败"})
            job_id = PUB_NEXT if publications else PUB
            posted["publication"] = publications[job_id] = request.post_data_json
            return route.fulfill(
                status=202, json={"jobId": job_id, "kind": "publication", "status": "pending"}
            )
        if path in {f"/api/creation/jobs/{job_id}/packages" for job_id in publications}:
            job_id = path.split("/")[-2]
            if job_id == PUB_NEXT and posted.pop("hold_packages", False):
                pending_packages.append(route)
                return
            rows = [
                {"jobId": PKG, "status": "completed", "parentReceiptSha256": PUB_RECEIPTS[job_id]}
            ]
            return route.fulfill(
                json={
                    "jobs": rows
                    if posted.get("batch", {}).get("publicationJobId") == job_id
                    else []
                }
            )
        if path == "/api/creation/package-batches":
            if request.method == "POST":
                posted["batch"] = json.loads(request.post_data)
                return route.fulfill(status=202, json={"batchId": "f" * 32})
            batches = (
                [
                    {
                        "batchId": "f" * 32,
                        "status": "completed",
                        "items": [
                            {
                                "jobId": PKG,
                                "status": "completed",
                                "profile": posted["batch"]["profiles"][0],
                            },
                        ],
                    }
                ]
                if "batch" in posted
                else []
            )
            return route.fulfill(json={"batches": batches})
        if path.split("/")[-1] in publications or path == f"/api/creation/jobs/{PKG}":
            return route.fulfill(json={"jobId": path[-32:], "status": "completed"})
        if path == f"/api/creation/jobs/{RENDER}/publication":
            return route.fulfill(json=draft)
        if path in {f"/api/creation/jobs/{job_id}/publication" for job_id in publications}:
            job_id = path.split("/")[-2]
            saved = {
                **draft,
                **publications[job_id],
                "publicationJobId": job_id,
                "publicationReceiptSha256": PUB_RECEIPTS[job_id],
            }
            return route.fulfill(json=saved)
        if path == f"/api/creation/jobs/{PKG}/package":
            package = {
                "publicationJobId": posted["batch"]["publicationJobId"],
                "generationStatus": "completed",
                "localChecks": "pass",
                "profile": {"Platform": "bilibili"},
                "validation": {
                    "checks": {"width": "pass"},
                    "facts": {
                        "width": 160,
                        "height": 90,
                        "frames": 150,
                        "fps": draft["fps"],
                    },
                },
                "artifacts": {
                    "package.zip": {
                        "sizeBytes": len(package_bytes),
                        "sha256": hashlib.sha256(package_bytes).hexdigest(),
                    }
                },
            }
            return route.fulfill(json=package)
        return route.continue_()

    exported_path = service.repository / "artifacts/project/exports/bilibili-package.zip"
    server = create_server("127.0.0.1", 0, service.repository)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{server.server_port}"
    try:
        with playwright.sync_playwright() as runtime:
            browser = runtime.chromium.launch(headless=True)
            page = browser.new_page(viewport={"width": 1366, "height": 860})
            errors = []
            page.on("pageerror", lambda error: errors.append(str(error)))
            page.route(lambda url: "/api/creation/" in url, answer)
            page.goto(base + "/studio")
            page.get_by_role("tab", name="发布").click()
            title = page.locator("[aria-label=发布信息] input").first
            playwright.expect(title).to_have_value("游戏 · 目标")
            playwright.expect(page.get_by_label("方案活动备忘")).to_contain_text("先核对音乐授权")
            playwright.expect(page.get_by_label("活动要求核对")).to_contain_text("旧版条款须竖屏")
            page.get_by_role("button", name="重新加载平台预设").click()
            # Packaging waits for saved copy.
            playwright.expect(page.get_by_role("button", name="生成平台包")).to_be_disabled()
            # Stage B: within the AI budget one click fills title/description/tags (unsaved).
            with page.expect_request(
                lambda request: (
                    request.url.endswith("/reasoning")
                    and request.post_data_json.get("action") == "execute_budget"
                )
            ):
                page.get_by_role("button", name="让 AI 写标题、简介和标签").click()
            playwright.expect(page.get_by_role("button", name="保存发布信息")).to_be_disabled()
            pending_copy[0].fulfill(json=copy_result)
            playwright.expect(title).to_have_value("新手必看：三分钟看懂玩法")
            playwright.expect(page.get_by_label("AI文案状态")).to_contain_text("已填入")
            assert posted["reasoning"] == ["prepare_copy", "execute_budget"]
            title.fill("三分钟看懂玩法")
            # Draft copy survives switching to other workspaces.
            asked = []

            def on_dialog(dialog):
                if dialog.type == "beforeunload":
                    dialog.accept()
                else:
                    asked.append(dialog.message)
                    dialog.dismiss()

            page.on("dialog", on_dialog)
            page.get_by_role("tab", name="剪辑").click()
            playwright.expect(page.get_by_role("tab", name="剪辑")).to_have_attribute(
                "aria-selected", "true"
            )
            page.get_by_role("tab", name="素材").click()
            page.get_by_role("tab", name="发布").click()
            playwright.expect(title).to_have_value("三分钟看懂玩法")
            assert not asked
            cover_title = page.get_by_role("textbox", name=re.compile("^封面标题"))
            cover_title.fill("三分钟实战")
            page.reload()
            playwright.expect(title).to_have_value("三分钟看懂玩法")
            playwright.expect(cover_title).to_have_value("三分钟实战")
            assert "publication" not in posted
            posted["reject_publication"] = True
            page.get_by_role("button", name="保存发布信息").click()
            playwright.expect(page.get_by_text("测试：保存暂时失败")).to_be_visible()
            page.reload()
            playwright.expect(title).to_have_value("三分钟看懂玩法")
            playwright.expect(cover_title).to_have_value("三分钟实战")
            page.get_by_role("button", name="保存发布信息").click()
            playwright.expect(page.get_by_text("已保存的版本")).to_be_visible()
            assert posted["publication"]["title"] == "三分钟看懂玩法"
            assert "先核对音乐授权" not in json.dumps(posted["publication"], ensure_ascii=False)
            assert posted["publication"]["tags"] == ["游戏", "玩法展示"]
            assert posted["publication"]["expectedRenderReceiptSha256"] == DIGEST
            assert posted["publication"]["coverTitle"] == "三分钟实战"
            playwright.expect(cover_title).to_have_value("三分钟实战")
            # Duplicate-only edits are still pending, even though their unique set is unchanged.
            tags = page.get_by_role("textbox", name=re.compile("^标签（"))
            save_copy = page.get_by_role("button", name="保存发布信息", exact=True)
            create_package = page.get_by_role("button", name="生成平台包", exact=True)
            playwright.expect(save_copy).to_be_disabled()
            playwright.expect(create_package).to_be_enabled()
            page.get_by_text("B站 导出规格", exact=True).click()
            width = page.get_by_label("B站 视频宽度", exact=True)
            count = page.get_by_label("B站 最多标签数", exact=True)
            playwright.expect(count).to_have_value("")
            preview = page.get_by_label("B站活动要求核对", exact=True)
            width.fill("641")
            playwright.expect(preview).to_contain_text("暂无法核对")
            playwright.expect(create_package).to_be_disabled()
            playwright.expect(
                page.get_by_text("B站 视频宽度请填 16 到 3840 的偶数。", exact=True)
            ).to_be_visible()
            width.fill("640")
            playwright.expect(preview).to_contain_text("按导出设置预估")
            playwright.expect(preview).to_contain_text("画幅 · 符合")
            playwright.expect(preview).to_contain_text("最短时长 · 符合")
            page.get_by_label("B站 视频适配", exact=True).select_option("crop")
            count.fill("0")
            page.get_by_label("B站 必需标签（每行一个）").fill("游戏\n实测")
            minimum = page.get_by_label("B站 最短时长（毫秒）", exact=True)
            minimum.fill("36000001")
            playwright.expect(create_package).to_be_disabled()
            minimum.fill("")
            playwright.expect(create_package).to_be_enabled()
            assert "batch" not in posted
            tags.fill("游戏，玩法展示, 游戏")
            playwright.expect(save_copy).to_be_enabled()
            playwright.expect(create_package).to_be_disabled()
            page.reload()
            playwright.expect(tags).to_have_value("游戏，玩法展示, 游戏")
            playwright.expect(create_package).to_be_disabled()
            save_copy.click()
            playwright.expect(page.get_by_text("标签不能重复。", exact=True)).to_be_visible()
            assert list(publications) == [PUB] and "batch" not in posted
            tags.fill("游戏，玩法展示")
            playwright.expect(save_copy).to_be_disabled()
            playwright.expect(create_package).to_be_enabled()
            page.get_by_text("B站 导出规格", exact=True).click()
            playwright.expect(width).to_have_value("640")
            playwright.expect(count).to_have_value("0")
            playwright.expect(page.get_by_label("B站 视频适配", exact=True)).to_have_value("crop")
            # This fixture deliberately has no decoded MP4. Never choose an unseen frame.
            page.get_by_role("button", name="用当前画面做封面").click()
            playwright.expect(
                page.get_by_text("请等画面加载和定位完成后再选择封面。")
            ).to_be_visible()
            playwright.expect(save_copy).to_be_disabled()
            package_section = page.get_by_label("平台包", exact=True)
            package_section.get_by_text("调整各平台时长和文案（可选）", exact=True).click()
            duration = package_section.get_by_label("B站 时长（秒）", exact=True)
            duration.fill("5")
            playwright.expect(preview).to_contain_text("5.000 秒（150 帧）")
            playwright.expect(preview).to_contain_text("最短时长 · 待调整")
            duration.fill("")
            own = package_section.get_by_label("B站 单独编辑发布文案", exact=True)
            own.check()
            package_section.get_by_label("B站 标签（每行一个）", exact=True).fill("其他")
            playwright.expect(preview).to_contain_text("标签 #游戏 · 待调整")
            own.uncheck()
            playwright.expect(preview).to_contain_text("标签 #游戏 · 符合")
            opening = package_section.get_by_role("textbox", name="B站 开场文案")
            opening.fill("保留这段开场")
            platform_toggle = package_section.get_by_role(
                "checkbox", name=re.compile(r"^B站(?: · 尚未提交)?$")
            )
            platform_toggle.uncheck()
            page.reload()
            playwright.expect(page.get_by_text("已保存的版本")).to_be_visible()
            playwright.expect(platform_toggle).not_to_be_checked()
            platform_toggle.check()
            package_section.get_by_text("调整各平台时长和文案（可选）", exact=True).click()
            playwright.expect(opening).to_have_value("保留这段开场")
            # Saving new general copy must carry the platform-only text forward.
            title.fill("三分钟看懂玩法 2")
            posted["hold_packages"] = True
            with page.expect_request(f"**/jobs/{PUB_NEXT}/packages?*"):
                page.get_by_role("button", name="保存发布信息").click()
            playwright.expect(page.get_by_text("已保存的版本")).to_be_visible()
            # The previous edition must be reopenable even if the package lookup
            # never completes, or the user reloads immediately after seeing success.
            old_draft = page.evaluate(
                """id => {
                const key = Object.keys(localStorage).find(k =>
                    k.startsWith("studio-publication-v1:draft:") && k.includes(id));
                return JSON.parse(localStorage.getItem(key)).data;
            }""",
                PUB,
            )
            assert old_draft["form"] is None
            assert old_draft["values"]["bilibili"]["opening"] == "保留这段开场"
            pending_packages.pop().fulfill(json={"jobs": []})
            package_section.get_by_text("调整各平台时长和文案（可选）", exact=True).click()
            playwright.expect(opening).to_have_value("保留这段开场")
            # J1 2026-11-11: copy buttons were useless and are gone; the cover is part of the
            # publish info (saved cover shown once saved).
            playwright.expect(page.get_by_role("button", name="复制标题")).to_have_count(0)
            playwright.expect(page.get_by_text("封面（保存前可选）")).to_be_visible()
            # With no platform ticked, the reason is shown next to the disabled button.
            boxes = page.locator("[aria-label=平台包] input[type=checkbox]")
            ticked = [i for i in range(boxes.count()) if boxes.nth(i).is_checked()]
            for i in ticked:
                boxes.nth(i).uncheck()
            playwright.expect(page.get_by_role("status", name="平台包状态")).to_have_text(
                "至少勾选一个平台"
            )
            playwright.expect(page.get_by_role("button", name="生成平台包")).to_be_disabled()
            for i in ticked:
                boxes.nth(i).check()
            playwright.expect(page.get_by_role("status", name="平台包状态")).to_have_count(0)
            page.get_by_role("button", name="生成平台包").click()
            playwright.expect(page.get_by_role("link", name="下载平台包（zip）")).to_have_attribute(
                "href", f"/api/creation/jobs/{PKG}/package-files/package.zip?download=1"
            )
            measured = page.get_by_label("平台包活动要求", exact=True)
            playwright.expect(measured).to_contain_text("平台包实测")
            playwright.expect(measured).to_contain_text("160×90")
            playwright.expect(measured).to_contain_text("画幅 · 待调整")
            playwright.expect(measured).to_contain_text("最短时长 · 待调整")
            # Click the link and read bytes from the real media HTTP handler.
            link = page.get_by_role("link", name="下载平台包（zip）")
            playwright.expect(link).to_have_attribute("download", "package.zip")
            page.get_by_text("投稿账号（原型）", exact=True).click()
            playwright.expect(page.get_by_text("B站 · 未登录 · 暂未开放连接")).to_be_visible()
            direct = page.get_by_role("link", name="直接下载 ZIP")
            local = page.get_by_role("button", name="保存到本机导出目录")
            playwright.expect(direct).to_have_count(0)
            page.evaluate("""() => {
                window.showSaveFilePicker = async () => { throw new DOMException("cancel", "AbortError"); };
            }""")
            link.click()
            playwright.expect(page.get_by_text("已取消选择保存位置。", exact=False)).to_be_visible()
            playwright.expect(direct).to_be_visible()
            playwright.expect(local).to_be_enabled()
            assert "zip_requests" not in posted and "local_export" not in posted

            page.evaluate("""() => {
                window.pickerDenied = 0;
                window.showSaveFilePicker = async () => {
                    window.pickerDenied++;
                    throw new DOMException("denied", "NotAllowedError");
                };
            }""")
            link.click()
            playwright.expect(page.get_by_text("无法打开保存位置。", exact=False)).to_be_visible()
            with page.expect_download() as browser_fallback:
                direct.click()
            assert browser_fallback.value.suggested_filename == "package.zip"
            assert browser_fallback.value.path().read_bytes() == package_bytes
            assert page.evaluate("window.pickerDenied") == 1 and "local_export" not in posted

            page.evaluate("""() => {
                window.showSaveFilePicker = async () => ({
                    name: "package.zip",
                    async createWritable() {
                        return new WritableStream({write() { throw new Error("test stream failure"); }});
                    },
                });
            }""")
            archive_route = "**/package-files/package.zip?*"
            page.route(archive_route, lambda route: route.fulfill(status=404, body=""), times=1)
            link.click()
            playwright.expect(page.get_by_text("无法读取此平台包。", exact=False)).to_be_visible()
            link.click()
            playwright.expect(
                page.get_by_text("无法将 ZIP 写入所选位置。", exact=False)
            ).to_be_visible()
            playwright.expect(direct).to_be_visible()
            local.click()
            playwright.expect(
                page.get_by_text("已保存到本机导出目录。", exact=True)
            ).to_be_visible()
            playwright.expect(page.get_by_text(str(exported_path), exact=False)).to_be_visible()
            assert posted["local_export"] == {"projectId": "artifacts/project", "jobId": PKG}

            page.evaluate("""() => {
                window.showSaveFilePicker = async ({suggestedName}) => {
                    const directory = await navigator.storage.getDirectory();
                    return directory.getFileHandle(suggestedName, {create: true});
                };
            }""")
            # The writable is committed only after the entire expected archive arrives.
            page.evaluate("""async () => {
                const file = await window.showSaveFilePicker({suggestedName: "package.zip"});
                const stream = await file.createWritable();
                await stream.write("previous");
                await stream.close();
            }""")
            for code, extra, body in (
                (206, {"Content-Range": "bytes 0-2/42"}, package_bytes[:3]),
                (200, {"Content-Range": "bytes 0-2/42"}, package_bytes),
                (200, {}, package_bytes[:3]),
                (200, {}, b"x" * len(package_bytes)),
            ):

                def bad_archive(route, _request, code=code, extra=extra, body=body):
                    route.fulfill(
                        status=code, headers={"Content-Type": "application/zip", **extra}, body=body
                    )

                page.route(archive_route, bad_archive, times=1)
                with page.expect_response(lambda r: "/package-files/package.zip" in r.url):
                    link.click()
                playwright.expect(local).to_be_enabled()
                playwright.expect(direct).to_be_visible()
                playwright.expect(page.get_by_text("已保存 ZIP：package.zip")).to_have_count(0)
                assert (
                    page.evaluate("""async () => {
                    const file = await window.showSaveFilePicker({suggestedName: "package.zip"});
                    return (await file.getFile()).text();
                }""")
                    == "previous"
                )
            page.get_by_role("button", name="重新读取本版平台包").click()
            playwright.expect(
                page.get_by_text("已重新读取本版 1 条平台包记录，未重新生成。")
            ).to_be_visible()
            link.click()
            playwright.expect(page.get_by_text("已保存 ZIP：package.zip")).to_be_visible()
            saved = page.evaluate("""async () => {
                const directory = await navigator.storage.getDirectory();
                const handle = await directory.getFileHandle("package.zip");
                return Array.from(new Uint8Array(await (await handle.getFile()).arrayBuffer()));
            }""")
            assert bytes(saved) == package_bytes
            page.evaluate("() => { window.showSaveFilePicker = undefined; }")
            with page.expect_download() as downloaded:
                link.click()
            download = downloaded.value
            assert download.suggested_filename == "package.zip" and download.failure() is None
            assert download.path().read_bytes() == package_bytes
            with zipfile.ZipFile(download.path()) as package:
                assert package.read("video.mp4") == b"fixture-video"
            assert posted["batch"]["publicationJobId"] == PUB_NEXT
            spec = validate_profile(posted["batch"]["profiles"][0])
            assert spec["Platform"] == "bilibili"
            assert spec["RuleVersion"].startswith("local-v2-edited-")
            assert spec["Fields"]["video"]["width"] == 640
            assert spec["Fields"]["video"]["fit"] == "crop"
            assert spec["Fields"]["limits"]["tagMaxCount"] == 0
            assert spec["Fields"]["limits"]["minDurationMs"] is None
            assert spec["Fields"]["limits"]["requiredTags"] == ["游戏", "实测"]
            assert load_platform_profiles()[0]["Fields"]["video"]["width"] == 1280
            assert not errors
            browser.close()
    finally:
        server.shutdown()
        server.server_close()
