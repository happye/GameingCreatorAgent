"""Real Studio uploads, version persistence and FFmpeg export; fake planning/voices."""

# ruff: noqa: F811

import json
import struct
import subprocess
import zlib

from test_overlay_assets import chunk
from test_studio_audio_graph_browser import engine, service, studio_audio  # noqa: F401


def green_png():
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 6, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress((b"\0" + b"\0\xff\0\xff" * 2) * 2))
        + chunk(b"IEND", b"")
    )


def canvas_pixel(page, tools, tmp_path, name):
    canvas = page.locator(".program-frame")
    path = tmp_path / f"{name}.png"
    canvas.screenshot(path=str(path))
    size = canvas.bounding_box()
    # Sample inside the top-left 20%-wide green image, away from codec edges.
    x, y = int(size["width"] * 0.2), int(size["height"] * 0.2)
    result = subprocess.run(
        [
            str(tools),
            "-v",
            "error",
            "-i",
            str(path),
            "-vf",
            f"crop=1:1:{x}:{y}",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-threads",
            "1",
            "-",
        ],
        capture_output=True,
        check=True,
        timeout=20,
    )
    return tuple(result.stdout)


def test_png_text_save_reload_preview_and_export(studio_audio, service, tmp_path):  # noqa: F811
    from playwright.sync_api import expect

    page = studio_audio
    origin = page.url.removesuffix("/studio")
    page.get_by_role("tab", name="叠加", exact=True).click()
    page.get_by_label("上传PNG或GIF叠加", exact=True).set_input_files(
        {"name": "green.png", "mimeType": "image/png", "buffer": green_png()}
    )
    panel = page.locator(".overlay-row").first
    expect(panel).to_be_visible()
    for label, value in (("横向位置%", "10"), ("纵向位置%", "10"), ("宽度%", "20")):
        panel.get_by_label(label, exact=True).fill(value)
        panel.get_by_label(label, exact=True).press("Tab")
    page.get_by_label("叠加文字", exact=True).fill("中文玩法提示")
    page.get_by_role("button", name="添加文字", exact=True).click()
    expect(page.locator(".overlay-row")).to_have_count(2)
    expect(page.locator(".overlay-scale img")).to_have_count(2)
    page.get_by_role("button", name="保存版本", exact=True).click()
    expect(page.get_by_role("status", name="版本保存状态")).to_have_text(
        "修改镜头、声音或叠加后可保存新版本", timeout=15000
    )
    remembered = page.evaluate("JSON.parse(localStorage.getItem('studio-last-job-v1'))")
    revision = remembered["artifacts/project"]["id"]
    editor = page.request.get(
        f"{origin}/api/creation/jobs/{revision}/edit?planId=hook-first"
    ).json()
    assert len(editor["overlays"]["items"]) == 2
    assert editor["overlays"]["items"][1]["text"] == "中文玩法提示"
    # Saved versions are also openable from the visible works list.
    page.get_by_role("tab", name="素材", exact=True).click()
    versions = page.locator("details.group").filter(
        has=page.locator("summary").filter(has_text="剪辑版本")
    )
    versions.locator("summary").click()
    expect(versions.get_by_role("button").first).to_be_enabled()
    versions.get_by_role("button").first.click()
    expect(page.get_by_text("已保存的版本", exact=True)).to_be_visible()
    page.reload()
    page.get_by_role("tab", name="叠加", exact=True).click()
    expect(page.locator(".overlay-row")).to_have_count(2)
    expect(page.locator(".overlay-scale img")).to_have_count(2)
    page.locator(".overlay-scale img").first.wait_for()
    page.wait_for_function(
        "() => [...document.querySelectorAll('.overlay-scale img')].every(i => i.complete && i.naturalWidth)"
    )
    tools = service.repository / ".tools/ffmpeg/bin/ffmpeg.exe"
    pixel = canvas_pixel(page, tools, tmp_path, "overlay-preview")
    assert pixel[1] > 220 and max(pixel[0], pixel[2]) < 25, pixel
    page.get_by_role("button", name="导出成片", exact=True).click()
    expect(page.get_by_role("button", name="成片", exact=True)).to_be_visible(timeout=60000)
    video = page.locator("video[controls]")
    expect(video).to_be_visible()
    # Export is already composited: the live sprite layer must be hidden in result mode.
    expect(page.locator(".program-frame")).to_be_hidden()
    jobs = page.request.get(f"{origin}/api/creation/jobs?projectId=artifacts/project").json()[
        "jobs"
    ]
    render = next(job for job in jobs if job["kind"] == "render")
    receipt = json.loads((service.directory(render["jobId"]) / "result/receipt.json").read_text())
    assert receipt["overlays"] == editor["overlays"]
    assert_rendered_pixels(tools, service.directory(render["jobId"]) / "result/video.mp4")


def assert_rendered_pixels(tools, rendered):
    pixels = subprocess.run(
        [
            str(tools),
            "-v",
            "error",
            "-i",
            str(rendered),
            "-frames:v",
            "1",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "-threads",
            "1",
            "-",
        ],
        capture_output=True,
        check=True,
        timeout=20,
    ).stdout
    offset = (144 * 1280 + 256) * 3
    pixel = pixels[offset : offset + 3]
    assert pixel[1] > 220 and max(pixel[0], pixel[2]) < 25, pixel
    # The Chinese sprite is visibly white in the same exported frame.
    top = pixels[: 256 * 1280 * 3]
    assert sum(min(top[i : i + 3]) > 220 for i in range(0, len(top), 3)) > 100


def test_overlay_clock_validation_reset_and_clear(studio_audio):
    from playwright.sync_api import expect

    page = studio_audio
    result = page.evaluate("""async () => {
        const {overlayFrame,overlayOpacity,overlayGeometry}=await import('/assets/studio/overlays.js');
        const item={startFrame:65,endFrame:130,fadeInFrames:0,fadeOutFrames:0,x:4250,y:3667,width:1000};
        return {frames:[30,60,120].flatMap(fps => [65,127,130].map(n=>overlayFrame(n*1e6/fps,fps))),
          before:overlayFrame((65-.00001)*1e6/30,30),
          alpha:[64,65,129,130].map(n=>overlayOpacity(item,overlayFrame(n*1e6/30,30))),
          geometry:overlayGeometry(item,{width:2,height:2},40,30)};
    }""")
    assert result == {
        "frames": [65, 127, 130] * 3,
        "before": 64,
        "alpha": [0, 1, 1, 0],
        "geometry": {"x": 17, "y": 11, "width": 4, "height": 4},
    }
    page.get_by_role("tab", name="叠加", exact=True).click()
    page.get_by_label("叠加文字", exact=True).fill("淡出提示")
    page.get_by_role("button", name="添加文字", exact=True).click()
    panel = page.locator(".overlay-row")
    expect(panel).to_have_count(1)
    panel.get_by_label("结束秒", exact=True).fill("999")
    expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_disabled()
    expect(page.get_by_role("alert")).to_contain_text("时长内")
    page.get_by_role("button", name="撤销修改", exact=True).click()
    expect(panel).to_have_count(0)
    page.get_by_label("叠加文字", exact=True).fill("保留后清除")
    page.get_by_role("button", name="添加文字", exact=True).click()
    expect(panel).to_have_count(1)
    page.get_by_role("button", name="保存版本", exact=True).click()
    expect(page.get_by_role("status", name="版本保存状态")).to_have_text(
        "修改镜头、声音或叠加后可保存新版本"
    )
    page.get_by_role("button", name="删除图层", exact=True).click()
    page.get_by_role("button", name="保存版本", exact=True).click()
    expect(page.get_by_role("status", name="版本保存状态")).to_have_text(
        "修改镜头、声音或叠加后可保存新版本"
    )
    page.reload()
    page.get_by_role("tab", name="叠加", exact=True).click()
    expect(panel).to_have_count(0)


def test_late_asset_registration_cannot_restore_reset_layers(studio_audio):
    from playwright.sync_api import expect

    page = studio_audio
    page.get_by_role("tab", name="叠加", exact=True).click()
    page.get_by_label("叠加文字", exact=True).fill("先添加")
    with page.expect_response("**/api/creation/overlay-assets") as response:
        page.get_by_role("button", name="添加文字", exact=True).click()
    asset = response.value.json()
    expect(page.locator(".overlay-row")).to_have_count(1)
    pending = []
    page.route("**/api/creation/overlay-assets", lambda route: pending.append(route))
    page.get_by_label("叠加文字", exact=True).fill("迟到的登记")
    with page.expect_request("**/api/creation/overlay-assets"):
        page.get_by_role("button", name="添加文字", exact=True).click()
    expect(page.get_by_text("正在登记叠加素材…", exact=True)).to_be_visible()
    page.get_by_role("button", name="撤销修改", exact=True).click()
    expect(page.locator(".overlay-row")).to_have_count(0)
    assert len(pending) == 1
    pending[0].fulfill(status=200, json=asset)
    expect(page.get_by_text("正在登记叠加素材…", exact=True)).to_have_count(0)
    expect(page.locator(".overlay-row")).to_have_count(0)
    expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_disabled()


def test_opening_and_shot_label_save_reopen_and_burn_into_the_movie(studio_audio, service):
    """Two 2-second shots with a 1-second overlap; generated source is solid red."""
    from playwright.sync_api import expect

    page = studio_audio
    origin = page.url.removesuffix("/studio")
    panel = page.get_by_role("tab", name="叠加", exact=True)
    panel.click()
    field = page.get_by_label("叠加文字", exact=True)
    rows = page.locator(".overlay-row")
    opening = page.get_by_role("button", name="添加开场标题", exact=True)
    game = page.get_by_role("button", name="添加本镜游戏名", exact=True)
    field.fill("测" * 33)
    opening.click()
    expect(page.locator(".overlay-panel [role=alert]")).to_contain_text("32")
    expect(rows).to_have_count(0)
    field.fill("攻略速览")
    opening.click()
    expect(rows).to_have_count(1)
    expect(rows.first.get_by_label("结束秒", exact=True)).to_have_value("2")
    expect(rows.first.get_by_label("淡入秒", exact=True)).to_have_value("0.2")
    page.locator(".timeline .clip").last.click()
    page.get_by_label("镜头字幕", exact=True).fill("一起来看看")
    panel.click()
    field.fill("演示游戏")
    game.click()
    expect(rows).to_have_count(2)
    expect(rows.last.get_by_label("开始秒", exact=True)).to_have_value("2")
    expect(rows.last.get_by_label("结束秒", exact=True)).to_have_value("3")
    page.get_by_role("button", name="撤销一步", exact=True).click()
    expect(rows).to_have_count(1)
    page.get_by_role("button", name="重做", exact=True).click()
    expect(rows).to_have_count(2)
    page.get_by_role("button", name="保存版本", exact=True).click()
    expect(page.get_by_role("status", name="版本保存状态")).to_have_text(
        "修改镜头、声音或叠加后可保存新版本", timeout=15000
    )
    page.reload()
    panel.click()
    expect(rows.first).to_contain_text("开场标题")
    expect(rows.last).to_contain_text("游戏名条")
    rows.last.get_by_label("图层文字", exact=True).fill("另一游戏")
    with page.expect_response("**/api/creation/overlay-assets") as response:
        rows.last.get_by_role("button", name="更新文字").click()
    assert response.value.json()["preset"] == "game"
    expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_enabled()
    page.get_by_role("button", name="保存版本", exact=True).click()
    expect(page.get_by_role("status", name="版本保存状态")).to_have_text(
        "修改镜头、声音或叠加后可保存新版本", timeout=15000
    )
    page.get_by_role("tab", name="导出", exact=True).click()
    page.locator(".subtitle-choice").select_option("burn")
    page.get_by_role("button", name="导出成片", exact=True).click()
    expect(page.get_by_role("button", name="成片", exact=True)).to_be_visible(timeout=45000)
    jobs = page.request.get(f"{origin}/api/creation/jobs?projectId=artifacts/project").json()[
        "jobs"
    ]
    result = service.directory(next(j["jobId"] for j in jobs if j["kind"] == "render")) / "result"
    receipt = json.loads((result / "receipt.json").read_bytes())
    assert [(i["text"], i["startFrame"], i["endFrame"]) for i in receipt["overlays"]["items"]] == [
        ("攻略速览", 0, 60),
        ("另一游戏", 60, 90),
    ]
    assert "一起来看看" in (result / "subtitles.srt").read_text(encoding="utf-8-sig")
    raw = subprocess.run(
        [
            str(service.repository / ".tools/ffmpeg/bin/ffmpeg.exe"),
            "-v",
            "error",
            "-i",
            str(result / "video.mp4"),
            "-vf",
            r"select=eq(n\,0)+eq(n\,30)+eq(n\,60)+eq(n\,75),scale=640:360",
            "-fps_mode",
            "passthrough",
            "-pix_fmt",
            "rgb24",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "-",
        ],
        check=True,
        capture_output=True,
        timeout=30,
    ).stdout
    # Fade starts invisible. The centre plate exists only during the opening,
    # the upper-left plate only on the unshared tail of shot 2. Burned
    # captions occupy a separate strip below both. Do not depend on glyph shapes.
    stride = 640 * 360 * 3
    assert len(raw) == 4 * stride

    def counts(part):
        result = []
        for n in range(4):
            pixels = raw[n * stride : (n + 1) * stride]
            region = pixels[part[0] * 640 * 3 : part[1] * 640 * 3]
            result.append(sum(min(region[i : i + 3]) > 180 for i in range(0, len(region), 3)))
        return result

    center, corner, caption = counts((90, 220)), counts((0, 80)), counts((260, 360))
    assert center[1] > 50 and max(center[0], center[2], center[3]) == 0, center
    assert corner[3] > 20 and max(corner[:3]) == 0, corner
    assert max(caption) > 20, caption


def test_card_output_clock_and_pending_selected_shot_change(studio_audio):
    from playwright.sync_api import expect

    page = studio_audio
    intervals = page.evaluate("""async () => {
        const {gameInterval} = await import("/assets/studio/overlays.js");
        const selected = {clipId:"b",outStartFrame:81,outFrames:90,transitionFrames:9};
        return [15,80,81].map(transitionFrames=>gameInterval([selected,{transitionFrames}],"b",195));
    }""")
    assert intervals == [
        {"startFrame": 90, "endFrame": 156},
        {"startFrame": 90, "endFrame": 91},
        None,
    ]
    overlay = page.get_by_role("tab", name="叠加", exact=True)
    page.locator(".timeline .clip").first.click(position={"x": 6, "y": 10})
    overlay.click()
    pending = []
    page.route("**/api/creation/overlay-assets", lambda route: pending.append(route))
    page.get_by_label("叠加文字", exact=True).fill("第一镜")
    with page.expect_request("**/api/creation/overlay-assets"):
        page.get_by_role("button", name="添加本镜游戏名", exact=True).click()
    expect(page.get_by_text("正在登记叠加素材…", exact=True)).to_be_visible()
    page.locator(".timeline .clip").last.press("Enter")
    overlay.click()
    pending[0].fulfill(response=pending[0].fetch())
    expect(page.locator(".overlay-panel [role=alert]")).to_contain_text("未套用字卡")
    expect(page.locator(".overlay-row")).to_have_count(0)
    expect(page.get_by_label("叠加文字", exact=True)).to_have_value("第一镜")


def test_title_reflows_on_text_update_without_overriding_explicit_geometry(studio_audio):
    from playwright.sync_api import expect

    page = studio_audio
    page.get_by_role("tab", name="叠加", exact=True).click()
    page.get_by_label("叠加文字", exact=True).fill("星" * 32)
    page.get_by_role("button", name="添加开场标题", exact=True).click()
    row = page.locator(".overlay-row")
    width = row.get_by_label("宽度%", exact=True)
    expect(width).to_have_value("76")
    row.get_by_label("结束秒", exact=True).fill("1.5")

    def update(text):
        row.get_by_label("图层文字", exact=True).fill(text)
        row.get_by_role("button", name="更新文字", exact=True).click()
        expect(row.get_by_role("button", name="更新文字", exact=True)).to_be_disabled()
        expect(page.get_by_role("button", name="保存版本", exact=True)).to_be_enabled()
        expect(row.get_by_label("结束秒", exact=True)).to_have_value("1.5")

    update("星")
    assert 0 < float(width.input_value()) < 30
    update("星" * 32)
    expect(width).to_have_value("76")
    width.fill("14")
    row.get_by_label("横向位置%", exact=True).fill("7")
    update("星")
    expect(width).to_have_value("14")
    expect(row.get_by_label("横向位置%", exact=True)).to_have_value("7")


def test_slide_label_preview_reopen_and_mp4_use_the_same_entry_frames(studio_audio, service):
    from playwright.sync_api import expect

    page = studio_audio
    origin = page.url.removesuffix("/studio")
    page.locator(".timeline .clip").last.click()
    panel = page.get_by_role("tab", name="叠加", exact=True)
    panel.click()
    page.get_by_label("叠加文字", exact=True).fill("滑入演示")
    page.get_by_role("button", name="添加左滑游戏名", exact=True).click()
    row = page.locator(".overlay-row")
    expect(row).to_contain_text("左滑游戏名条")
    expect(row.get_by_label("淡入秒", exact=True)).to_have_value("0")
    expect(row.get_by_label("开始秒", exact=True)).to_have_value("2")
    row.get_by_label("淡出秒", exact=True).fill("0")
    end = row.get_by_label("结束秒", exact=True)
    end.fill("2.1")
    expect(page.locator(".overlay-panel [role=alert]")).to_contain_text("5 帧")
    save = page.get_by_role("button", name="保存版本", exact=True)
    expect(save).to_be_disabled()
    end.fill("3")
    save.click()
    expect(page.get_by_role("status", name="版本保存状态")).to_have_text(
        "修改镜头、声音或叠加后可保存新版本", timeout=15000
    )
    page.reload()
    panel.click()
    expect(row).to_contain_text("左滑游戏名条")
    image = page.locator(".overlay-scale img")
    expect(image).to_have_count(1)
    slider = page.get_by_label("方案预览进度", exact=True)
    slider.fill("69")
    expect(image).to_have_css("opacity", "1")
    # 30 fps: first visible at 61, settled at 69. The fixture exports 1280x720.
    expect(image).to_have_css("left", "51px")
    width = image.evaluate("image => parseInt(image.style.width)")
    expected = []
    for local in range(10):
        remaining = 9 - local
        delta = (2 * (51 + width) * remaining**2 + 81) // 162
        slider.fill(str(60 + local))
        expect(image).to_have_css("left", f"{51 - delta}px")
        expected.append(51 + width - delta)
    page.get_by_role("button", name="导出成片", exact=True).click()
    expect(page.get_by_role("button", name="成片", exact=True)).to_be_visible(timeout=45000)
    jobs = page.request.get(f"{origin}/api/creation/jobs?projectId=artifacts/project").json()[
        "jobs"
    ]
    result = service.directory(next(j["jobId"] for j in jobs if j["kind"] == "render")) / "result"
    raw = subprocess.run(
        [
            str(service.repository / ".tools/ffmpeg/bin/ffmpeg.exe"),
            "-v",
            "error",
            "-i",
            str(result / "video.mp4"),
            "-vf",
            "trim=start_frame=60:end_frame=70,crop=1280:2:0:58",
            "-fps_mode",
            "passthrough",
            "-pix_fmt",
            "rgb24",
            "-threads",
            "1",
            "-f",
            "rawvideo",
            "-",
        ],
        check=True,
        capture_output=True,
        timeout=30,
    ).stdout
    stride = 1280 * 2 * 3
    assert len(raw) == 10 * stride
    # The transparent border of the sprite moves with it, so compare shifts
    # from its final right edge instead of inferring a hardcoded border width.
    edges = []
    for frame in range(10):
        # Blue distinguishes the plate from both the red image and the black side bars.
        blue = raw[frame * stride + 2 : frame * stride + 1280 * 3 : 3]
        edges.append(max((x for x, value in enumerate(blue) if value > 24), default=-1))
    assert edges[0] == -1 and expected[-1] - 16 <= edges[-1] < expected[-1]
    for edge, position in zip(edges[1:], expected[1:], strict=True):
        assert abs((edges[-1] - edge) - (expected[-1] - position)) <= 2, (edges, expected)


def three_color_gif(tools):
    # 4, 9, 2 centiseconds: a loop is 4.5 frames at 30 fps. Rounding its
    # length before repeating would drift, and wall-clock GIF playback would not seek.
    data = bytearray(
        subprocess.run(
            [
                str(tools),
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-pixel_format",
                "rgb24",
                "-video_size",
                "16x16",
                "-framerate",
                "10",
                "-i",
                "pipe:0",
                "-f",
                "gif",
                "pipe:1",
            ],
            input=b"".join(
                bytes(color) * 256 for color in [(0, 255, 0), (0, 0, 255), (255, 255, 0)]
            ),
            capture_output=True,
            check=True,
            timeout=20,
        ).stdout
    )
    blocks = [i for i in range(len(data)) if data.startswith(b"\x21\xf9\x04", i)]
    for index, delay in zip(blocks, (4, 9, 2), strict=True):
        data[index + 4 : index + 6] = bytes([delay, 0])
    return bytes(data)


def cropped_movie_colors(tools, path):
    result = subprocess.run(
        [
            str(tools),
            "-v",
            "error",
            "-i",
            str(path),
            "-vf",
            "crop=2:2:10:10",
            "-pix_fmt",
            "rgb24",
            "-threads",
            "1",
            "-frames:v",
            "25",
            "-f",
            "rawvideo",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
        timeout=20,
    )
    return [tuple(result.stdout[i : i + 3]) for i in range(0, len(result.stdout), 12)]


def gif_pixel_color(pixel):
    r, g, b = pixel[:3]
    return "blue" if b > 150 else "yellow" if r > 150 and g > 150 else "green" if g > 150 else "off"


def test_gif_overlay_pause_and_seek_match_export(studio_audio, service, tmp_path):
    from playwright.sync_api import expect

    page = studio_audio
    tools = service.repository / ".tools/ffmpeg/bin/ffmpeg.exe"
    tab = page.get_by_role("tab", name="叠加", exact=True)
    tab.click()
    page.get_by_label("上传PNG或GIF叠加", exact=True).set_input_files(
        {"name": "three-color.gif", "mimeType": "image/gif", "buffer": three_color_gif(tools)}
    )
    row = page.locator(".overlay-row")
    expect(row).to_have_count(1)
    row.get_by_label("开始秒", exact=True).fill("0.166667")  # output frame 5
    row.get_by_label("结束秒", exact=True).fill("0.8")  # output frame 24, exclusive
    page.get_by_role("button", name="保存版本", exact=True).click()
    expect(page.get_by_role("status", name="版本保存状态")).to_have_text(
        "修改镜头、声音或叠加后可保存新版本", timeout=15000
    )
    page.reload()
    tab.click()
    expect(row).to_have_count(1)
    selector = ".overlay-scale canvas[data-overlay-id]"
    seek = page.get_by_role("slider", name="方案预览进度")
    sprite = page.locator(selector)
    outcomes = {}
    for frame, name in (
        (4, "off"),
        (5, "green"),
        (8, "blue"),
        (9, "yellow"),
        (10, "green"),
        (14, "green"),
        (24, "off"),
        (6, "blue"),
    ):
        seek.evaluate(
            "(range, frame) => { range.value = frame; range.dispatchEvent(new Event('input', {bubbles:true})); }",
            frame,
        )
        if name == "off":
            expect(sprite).to_have_count(0)
        else:
            expect(sprite).to_be_visible()
            page.wait_for_function(
                """([selector, name]) => {
                  const sprite = document.querySelector(selector);
                  if (!sprite) return false;
                  const [r,g,b,a] = sprite.getContext('2d').getImageData(4,4,1,1).data;
                  return a === 255 && (b > 150 ? 'blue' : r > 150 && g > 150
                      ? 'yellow' : g > 150 ? 'green' : 'off') === name;
                }""",
                arg=[selector, name],
            )
        page.wait_for_function("""() => [...document.querySelectorAll('.program-frame > video')]
            .some(video => video.readyState >= 3 && Number(video.style.opacity) > 0)""")
        # Once the source is visible, verify the overlay isn't hidden under it.
        shown = gif_pixel_color(canvas_pixel(page, tools, tmp_path, f"gif-frame-{frame}"))
        assert shown == name, (frame, shown, name)
        outcomes[frame] = shown

    # In the real player, pausing after advancing keeps one decoded sprite on
    # screen instead of letting an animated <img> tick on wall time.
    page.get_by_role("button", name="预览方案", exact=True).click()
    page.wait_for_function("() => Number(document.querySelector('.preview-progress').value) > 7")
    page.get_by_role("button", name="暂停", exact=True).click()
    samples = sprite.evaluate("""async canvas => {
        const ctx = canvas.getContext('2d');
        const result = [];
        await new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)));
        for (let i = 0; i < 8; ++i) {
            result.push(Array.from(ctx.getImageData(4,4,1,1).data));
            await new Promise(resolve => setTimeout(resolve, 27));
        }
        return result;
    }""")
    assert samples[0][3] == 255 and samples.count(samples[0]) == len(samples)
    page.get_by_role("button", name="导出成片", exact=True).click()
    expect(page.get_by_role("button", name="成片", exact=True)).to_be_visible(timeout=60000)
    origin = page.url.removesuffix("/studio")
    jobs = page.request.get(f"{origin}/api/creation/jobs?projectId=artifacts/project").json()[
        "jobs"
    ]
    rendered = next(job for job in jobs if job["kind"] == "render")
    movie = service.directory(rendered["jobId"]) / "result/video.mp4"
    pixels = cropped_movie_colors(tools, movie)
    assert {frame: gif_pixel_color(pixels[frame]) for frame in outcomes} == outcomes


def test_director_decline_removes_fx_preview_without_replacing_source(studio_audio):
    """Exercise the same row component as the proposal before any saved change."""
    import base64

    from playwright.sync_api import expect

    page = studio_audio
    data = base64.b64encode(green_png()).decode()
    page.evaluate(
        """async dataBase64 => {
        const {h,render}=await import('/assets/vendor/preact.module.js');
        const {DirectionShotPreview}=await import('/assets/studio/direction.js');
        const body={kind:"image",fileName:"fx.png",dataBase64};
        const result=await fetch("/api/creation/overlay-assets",{
            method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)
        });
        if (!result.ok) throw Error("Fixture sprite failed to register");
        const asset=await result.json();
        const {runs:[run]}=await (await fetch("/api/runs?project=artifacts%2Fproject")).json();
        const row = {startFrame:30,url:run.videoUrl,sourceClock:run.sourceClock,
            choice:{clip:{startUs:0,endUs:1000000}}};
        const effect = {asset,layer:{kind:"image",overlayId:"a".repeat(32),assetId:asset.assetId,
            assetReceiptSha256:asset.assetReceiptSha256,startFrame:30,endFrame:60,x:0,y:0,
            width:10000,fadeInFrames:0,fadeOutFrames:0}};
        const mount=document.createElement("div");
        mount.id="direction-preview-test";
        mount.style.width="180px";
        document.body.append(mount);
        const update = effect => render(h(DirectionShotPreview,{row,effect,width:180,height:180}),mount);
        update(effect);
        const original=mount.querySelector("video");
        window.declinePreviewFx=() => {update(null);return original===mount.querySelector("video");};
    }""",
        data,
    )
    pane = page.locator("#direction-preview-test")
    page.wait_for_function(
        """() => {
            const sprite=document.querySelector("#direction-preview-test img[data-overlay-id]");
            return sprite?.complete && sprite.naturalWidth === 2;
        }"""
    )
    assert page.evaluate("() => window.declinePreviewFx()")
    expect(pane.locator("img[data-overlay-id]")).to_have_count(0)
    expect(pane.locator("video")).to_have_attribute("aria-label", "本镜原片")


def test_director_preview_first_play_uses_prepared_nonzero_source_clock(tmp_path):
    """Real local preparation and Chromium pixels, with no director/model request."""
    import os
    from pathlib import Path
    from shutil import copyfile

    import pytest
    from test_inspection_http import workspace

    pw = pytest.importorskip("playwright.sync_api")
    root = Path(__file__).resolve().parents[1]
    tools = tmp_path / ".tools/ffmpeg/bin"
    tools.mkdir(parents=True)
    for name in ("ffmpeg.exe", "ffprobe.exe"):
        os.link(root / ".tools/ffmpeg/bin" / name, tools / name)
    copyfile(root / "config.example.json", tmp_path / "config.example.json")
    project = "artifacts/clock"
    (tmp_path / project).mkdir(parents=True)
    video = tmp_path / "late.mp4"
    subprocess.run(
        [
            str(tools / "ffmpeg.exe"),
            "-v",
            "error",
            "-nostdin",
            "-f",
            "lavfi",
            "-i",
            "color=red:s=96x54:r=30:d=2",
            "-f",
            "lavfi",
            "-i",
            "color=blue:s=96x54:r=30:d=2",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:sample_rate=48000:duration=4",
            "-filter_complex",
            "[0:v][1:v]concat=n=2:v=1:a=0[v]",
            "-map",
            "[v]",
            "-map",
            "2:a",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-output_ts_offset",
            "2.5",
            str(video),
        ],
        check=True,
        timeout=20,
        capture_output=True,
    )
    with workspace(tmp_path) as base, pw.sync_playwright() as runtime:
        browser = runtime.chromium.launch(headless=True)
        page = browser.new_page()
        page.goto(base + "/studio")
        job = page.request.post(
            base + "/api/prepare-media-batch",
            data={
                "project": project,
                "paths": [str(video)],
                "profile": "frames",
                "maxCostCny": "0.10",
                "timeoutSeconds": 30,
            },
        )
        assert job.status == 202, job.text()
        status = f"/api/media-preparation?project={project}&job={job.json()['jobId']}"
        completed = page.evaluate(
            """async url => {
                const deadline=performance.now()+30000;
                do {
                    const job=await (await fetch(url)).json();
                    if (!job.live) return job;
                    await new Promise(resolve=>setTimeout(resolve,100));
                } while (performance.now()<deadline);
                throw Error('Local preparation did not finish');
            }""",
            status,
        )
        assert completed["status"] == "finished", completed
        assert (
            completed["result"]["modelInvocations"] == completed["result"]["newReservations"] == 0
        )
        (run,) = page.request.get(f"{base}/api/runs?project={project}").json()["runs"]
        assert run["preparedPreview"] and run["sourceClock"]["originUs"] > 2_000_000
        page.evaluate(
            """async run => {
            const {h,render}=await import('/assets/vendor/preact.module.js');
            const {placeShots,DirectionShotPreview}=await import('/assets/studio/direction.js');
            const candidate={
                run,event:{eventId:'blue',startUs:3000000,endUs:3500000},
                fact:'蓝色测试画面',imageUs:[3000000],url:run.videoUrl,
            };
            const [row]=placeShots([{event:1}],[candidate],[{startFrame:0,frames:15}]);
            if (row.choice.clip.startUs!==3000000 || row.choice.clip.endUs!==3500000)
                throw Error('Unexpected normalized test range');
            const mount=document.createElement('div');
            mount.style.width='360px';
            mount.id='director-clock-regression';
            document.body.prepend(mount);
            render(h(DirectionShotPreview,{row,effect:null,width:360,height:202,plain:true}),mount);
        }""",
            run,
        )
        player = page.locator("#director-clock-regression video")
        player.wait_for()
        page.wait_for_function(
            "() => document.querySelector('#director-clock-regression video').controls",
            timeout=8000,
        )
        # Do not manually seek the player. This is the first frame presented on ordinary play.
        shown = player.evaluate("""async video => {
            const frame = new Promise((resolve,reject) => {
                const deadline=setTimeout(()=>reject(Error('No video frame')),3000);
                video.requestVideoFrameCallback((_,data)=>{
                    clearTimeout(deadline);
                    const canvas=document.createElement('canvas');
                    canvas.width=canvas.height=1;
                    const context=canvas.getContext('2d');
                    context.drawImage(video,0,0,1,1);
                    resolve({time:data.mediaTime,rgb:[...context.getImageData(0,0,1,1).data]});
                });
            });
            video.muted=true;
            await video.play();
            return frame;
        }""")
        end = 3.5 + run["sourceClock"]["originUs"] / 1e6
        assert end - 0.55 < shown["time"] < end - 0.43, shown
        red, green, blue, _ = shown["rgb"]
        assert blue > 230 and max(red, green) < 30, shown
        page.wait_for_function(
            "() => document.querySelector('#director-clock-regression video').paused", timeout=2500
        )
        assert abs(player.evaluate("video => video.currentTime") - end) < 0.05
        browser.close()
