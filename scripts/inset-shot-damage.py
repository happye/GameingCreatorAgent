"""T01. Identify a captured readout as a still while gameplay remains at normal speed."""

import asyncio
import math
import os
import runpy
import sys
from fractions import Fraction
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

m = runpy.run_path(str(Path(__file__).with_name("align-shot-damage.py")))
s = m["s"]


def native_crops(src, out, plans):
    wanted = {src["times"][p["frame"]]: p for p in plans}
    with av.open(src["path"]) as media:
        stream = media.streams.video[0]
        origin = Fraction(src["identity"]["origin"])
        media.seek(int((origin + Fraction(min(wanted), 1000000)) / stream.time_base), stream=stream)
        for frame in media.decode(stream):
            us = int((frame.pts * frame.time_base - origin) * 1000000)
            if us not in wanted:
                continue
            p = wanted.pop(us)
            x, y, w, h = p["box"]
            assert frame.format.name == "yuv420p" and not any(v % 2 for v in p["box"])
            path = out / f"{p['frame']}.yuv"
            with path.open("xb") as f:
                for plane, k in zip(frame.planes, (1, 2, 2), strict=True):
                    a = np.ndarray((plane.height, plane.line_size), np.uint8, buffer=plane)
                    f.write(a[y // k : (y + h) // k, x // k : (x + w) // k].tobytes())
            assert path.stat().st_size == w * h * 3 // 2
            p["nativeSha"] = s["sha"](path)
            if not wanted:
                break
    assert not wanted


def overlay(plans):
    font = Path(os.environ["SystemRoot"]) / "Fonts" / "msyhbd.ttc"
    assert font.is_file()
    face = font.as_posix().replace(":", "\\:")
    pipeline = m["graph"](plans).removesuffix("[out]") + "[bg0]"
    offset = 0
    for j, p in enumerate(plans):
        start = offset + p["start"]
        end = offset + p["stop"]
        first = offset + p.get("comboStart", p["start"])
        if "comboStart" in p:
            end = offset + p["speechEnd"]
        p["interval"] = [first, end]
        p["reveal"] = start
        pipeline += f";[{j + 2}:v]scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p,pad=338:174:4:40:color=0x101727,drawbox=x=12:y=11:w=4:h=18:c=0xF0BF67:t=fill,drawtext=fontfile='{face}':text='定格回看':fontcolor=white:fontsize=18:x=25:y=10,drawtext=fontfile='{face}':text='连击与累计伤害':fontcolor=0xD1DCF1:fontsize=15:x=w-tw-14:y=12[card{j}]"
        background = f"[bg{j}]"
        if "replayStart" in p:
            a = offset + p["replayStart"]
            b = offset + len(p["frames"]) - 1
            on = f"enable='between(n,{a},{b})'"
            pipeline += (
                f";{background}drawbox=x=1100:y=32:w=148:h=46:c=0x101727@0.94:t=fill:{on},"
                f"drawbox=x=1112:y=44:w=6:h=22:c=0xF0BF67:t=fill:{on},"
                f"drawtext=fontfile='{face}':text='动作回放':fontcolor=white:fontsize=22:x=1132:y=43:{on}[marked{j}]"
            )
            background = f"[marked{j}]"
        card = f"[card{j}]"
        if first < start:
            pipeline = pipeline.replace("定格回看", "本段结果")
            pipeline += f";{card}split=2[partial{j}][full{j}];[partial{j}]crop=338:112:0:0[top{j}]"
            pipeline += f";{background}[top{j}]overlay=x=32:y=32:enable='between(n,{first},{start - 1})'[early{j}]"
            background, card = f"[early{j}]", f"[full{j}]"
        pipeline += (
            f";{background}{card}overlay=x=32:y=32:enable='between(n,{start},{end - 1})'[bg{j + 1}]"
        )
        offset += len(p["frames"])
    if "comboStart" in plans[0]:
        pipeline = pipeline.replace("scale=in_range=full:out_range=tv:out_color_matrix=bt709,", "")
    return pipeline.replace(f"[bg{len(plans)}]", "[out]")


def follow(plan, last, cut):
    start = plan["comboStart"]
    end = plan["speechEnd"]
    at = plan["frames"][plan["start"]]
    n = len(plan["frames"])
    assert at <= last < cut and start < end <= n

    def span(first, stop, count):
        assert 0 < stop - first <= count
        return [first + j * (stop - first) // count for j in range(count)]

    frames = list(range(at - start, at))
    if last + 1 == cut:
        frames += span(at, cut, n - start)
    else:
        frames += span(at, last + 1, end - start) + span(last + 1, cut, n - end)
    assert len(frames) == n and frames[start] == at and frames[-1] < cut
    plan["frames"] = frames
    plan["cut"] = cut
    plan["lastMatching"] = last


async def run(folder, mode="inset"):
    assert mode in ("inset", "dual", "follow", "replay", "cover")
    base = s["read"](folder / "onset.json")
    src = s["read"](folder.parents[5] / (base["source"] + ".json"))
    loc = s["read"](folder.parents[1] / "search.json")
    assert s["sha"](Path(src["path"])) == base["source"] == loc["source"]
    assert s["sha"](folder / "voice.wav") == base["audio"]
    plans = base["plans"]
    out = Path(mkdtemp(dir=folder, prefix=mode + "-"))
    print(out, flush=True)
    ids = [p["frames"][p["start"]] for p in plans]
    if mode != "inset":
        voice = s["read"](folder.parent / "voice.json")
        assert s["sha"](folder.parent / "voice.json") == base["voice"]
        for p, v, (i, combo, damage) in zip(
            plans, voice["rows"], [(422, "六", 4914), (591, "十二", 9782)], strict=True
        ):
            assert p["value"] == damage and p["frames"][p["start"]] == i
            onset = next(t for _, word, t in v["words"] if word == combo)
            p.update(
                comboStart=math.floor(onset * 30),
                speechEnd=math.ceil((v["last"] + 1) / 735),
                combo=combo,
                reference="development-visual",
            )
        if mode == "follow":
            follow(plans[0], 444, 454)
            follow(plans[1], 598, 599)
        if mode in ("replay", "cover"):
            for p, cut, i in zip(plans, (454, 599), ids, strict=True):
                first = i - p["comboStart"]
                live = list(range(first, cut))
                replay = list(range(cut - (len(p["frames"]) - len(live)), cut))
                assert 0 < replay[0] < first and len(live) > p["comboStart"]
                p.update(frames=live + replay, replayStart=len(live), cut=cut)
    images = dict(s["frames"](folder.parents[5], base["source"], ids, 1920, 1080, None))
    args = [
        ".tools/ffmpeg/bin/ffmpeg.exe",
        "-nostdin",
        "-loglevel",
        "error",
        "-n",
        "-i",
        src["path"],
        "-i",
        str(folder / "voice.wav"),
    ]
    for i, p in zip(ids, plans, strict=True):
        position = loc["records"][str(i)]
        x, y = position["x"] - 24, position["y"] - 78
        target = out / f"{i}.png"
        s["write"](target, images[i][y : y + 130, x : x + 330])
        p.update(image=s["sha"](target), frame=i, box=[x, y, 330, 130])
        if mode != "inset":
            args.extend(
                [
                    "-f",
                    "rawvideo",
                    "-pixel_format",
                    "yuv420p",
                    "-video_size",
                    "330x130",
                    "-colorspace",
                    "bt709",
                    "-color_range",
                    "tv",
                    "-i",
                    str(target.with_suffix(".yuv")),
                ]
            )
        else:
            args.extend(["-i", str(target)])
    if mode != "inset":
        native_crops(src, out, plans)
    clip = out / "inset.mp4"
    limit = m["MediaOutputLimit"](clip.resolve(), 24 * 1024**2)
    filt = overlay(plans)
    if mode == "follow":
        filt = filt.replace("本段结果", "慢放定格")
    if mode in ("replay", "cover"):
        filt = filt.replace("本段结果", "定格回看")
    if mode == "cover":
        for p in plans:
            p["panelPosition"] = [156, 190]
            x, y, w, h = p["box"]
            assert (
                156 <= x * 2 / 3
                and (x + w) * 2 / 3 <= 494
                and 190 <= y * 2 / 3
                and (y + h) * 2 / 3 <= 302
            )
        filt = filt.replace("overlay=x=32:y=32:", "overlay=x=156:y=190:")
    args.extend(
        [
            "-filter_complex",
            filt,
            "-map",
            "[out]",
            "-map",
            "1:a:0",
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
            "-c:a",
            "aac",
            "-b:a",
            "96k",
            "-fs",
            str(limit.max_bytes),
            str(clip),
        ]
    )
    await m["run_media_process"](
        args, m["e"]["d"]["CancellationContext"]("inset", 150), output_limit=limit
    )
    assert clip.stat().st_size < limit.max_bytes
    with av.open(str(clip)) as media:
        for j, f in enumerate(media.decode(video=0)):
            if any(p["interval"][0] == j for p in plans):
                s["write"](out / f"check-{j}.png", f.to_ndarray(format="rgb24"))
    s["s"]["lib"]["save"](
        out / "inset.json",
        dict(
            schemaVersion=1,
            parent=s["sha"](folder / "onset.json"),
            filter=filt,
            plans=plans,
            sha=s["sha"](clip),
        ),
    )


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1]), *sys.argv[2:]))
