"""L01/T03. Export and compare the reward overlay at a fixed source PTS."""

import asyncio
import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.media_process import MediaOutputLimit, run_media_process

s = runpy.run_path(str(Path(__file__).with_name("check-shot-emphasis.py")))
digest = s["digest"]


# Left and top edges in the pre-crop 1280 x 720 frame.
def protect(crop, regions, margin=8):
    """Move an even YUV420 crop only as far as needed, or decline the effect."""
    x, y, w, h = crop
    for axis, span, size in ((0, w, 1280), (1, h, 720)):
        low = max([0] + [r[axis + 2] + margin - span for r in regions])
        high = min([size - span] + [r[axis] - margin for r in regions])
        low = (low + 1) // 2 * 2
        high = high // 2 * 2
        if low > high:
            return (0, 0, 1280, 720)
        value = min(high, max(low, crop[axis] // 2 * 2))
        if axis == 0:
            x = value
        else:
            y = value
    return x, y, w, h


REWARD = (28, 516, 172, 556)
CASES = {
    "plain": (0, 0, 1280, 720),
    "center": (32, 18, 1216, 684),
    "left": protect((80, 44, 1120, 630), [REWARD]),
    "strong": (80, 44, 1120, 630),
}


def box(crop, rect=REWARD):
    left, top, w, h = crop
    x, y, r, b = rect
    return (
        round((x - left) * 1280 / w),
        round((y - top) * 720 / h),
        round((r - left) * 1280 / w),
        round((b - top) * 720 / h),
    )


async def export(folder, event, key, crop, *, seek=55, measure=REWARD):
    path = folder / (key + ".mp4")
    limit = MediaOutputLimit(path.resolve(), 12 * 1024**2)
    x, y, w, h = crop
    start = event["frames"][0]["pts"]
    filt = f"trim=start_pts={start},setpts=PTS-STARTPTS,select='not(mod(n,2))',setpts=N/(30*TB),scale=1280:720,crop={w}:{h}:{x}:{y},scale=1280:720"
    args = [
        ".tools/ffmpeg/bin/ffmpeg.exe",
        "-nostdin",
        "-loglevel",
        "error",
        "-n",
        "-copyts",
        "-ss",
        str(seek),
        "-i",
        event["path"],
        "-an",
        "-vf",
        filt,
        "-frames:v",
        "66",
        "-r",
        "30",
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-crf",
        "18",
        "-pix_fmt",
        "yuv420p",
        "-fs",
        str(limit.max_bytes),
        str(path),
    ]
    await run_media_process(args, CancellationContext("edge", 100), output_limit=limit)
    assert path.stat().st_size < limit.max_bytes
    left, top, right, bottom = box(crop, measure)
    patches = []
    with av.open(str(path)) as src:
        for i, f in enumerate(src.decode(video=0)):
            assert f.pts * f.time_base * 30 == i
            gray = f.to_ndarray(format="gray")
            patches.append(gray[top:bottom, max(0, left) : right])
    assert len(patches) == 66
    return dict(
        file=path.name,
        sha=digest(path),
        box=box(crop, measure),
        bright=[int((a > 180).sum()) for a in patches],
    )


async def main(folder):
    tail = folder / "tail.json"
    assert digest(tail) == tail.with_suffix(".sha256").read_text()
    event = next(
        e
        for e in json.loads(tail.read_bytes())["events"]
        if e["start"] == 56046444 and "无限暖暖" in e["path"]
    )
    assert digest(Path(event["path"])) == event["source"]
    with av.open(event["path"]) as c:
        v = c.streams.video[0]
        assert v.average_rate == 60 and v.time_base * 90000 == 1
    out = Path(mkdtemp(dir=folder, prefix="zoom-"))
    print(out, flush=True)
    rows = {}
    page = [
        '<!doctype html><meta charset=utf-8><title>边缘读数</title><style>body{background:#15283a;color:white;max-width:1100px;margin:auto;font:18px system-ui}main{display:grid;grid-template-columns:1fr 1fr;gap:10px}video{width:100%}button{padding:10px}</style><h1>边缘读数</h1><button onclick="go(0,true)">从头播放</button><button onclick="go(.5)">物品</button><button onclick="go(1.5)">数量</button><button onclick="go(2)">消失</button><main>'
    ]
    for (key, crop), title in zip(
        CASES.items(),
        ["原构图", "居中放大", "同幅度放大，保护读数", "大幅居中放大（反例）"],
        strict=True,
    ):
        r = await export(out, event, key, crop)
        rows[key] = r
        print(key, r["box"], r["bright"][::15])
        page.append(
            f'<section><p>{title}</p><video muted controls preload="auto" src="{key}.mp4"></video></section>'
        )
    page.append(
        '</main><script>function go(t,play=false){document.querySelectorAll("video").forEach(v=>{v.pause();v.currentTime=t;if(play)v.play()})}</script>'
    )
    (out / "index.html").write_text("".join(page), encoding="utf8")
    report = out / "zoom.json"
    report.write_text(
        json.dumps(dict(schemaVersion=1, event=event["event"], rows=rows)), encoding="utf8"
    )
    report.with_suffix(".sha256").write_text(digest(report))


if __name__ == "__main__":
    asyncio.run(main(Path(sys.argv[1])))
