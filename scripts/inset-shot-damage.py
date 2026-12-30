"""T01. Identify a captured readout as a still while gameplay remains at normal speed."""

import asyncio
import os
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av

m = runpy.run_path(str(Path(__file__).with_name("align-shot-damage.py")))
s = m["s"]


def overlay(plans):
    font = Path(os.environ["SystemRoot"]) / "Fonts" / "msyhbd.ttc"
    assert font.is_file()
    face = font.as_posix().replace(":", "\\:")
    pipeline = m["graph"](plans).removesuffix("[out]") + "[bg0]"
    offset = 0
    for j, p in enumerate(plans):
        start = offset + p["start"]
        end = offset + p["stop"]
        p["interval"] = [start, end]
        pipeline += f";[{j + 2}:v]scale=in_range=full:out_range=tv:out_color_matrix=bt709,format=yuv420p,pad=338:174:4:40:color=0x101727,drawbox=x=12:y=11:w=4:h=18:c=0xF0BF67:t=fill,drawtext=fontfile='{face}':text='定格回看':fontcolor=white:fontsize=18:x=25:y=10,drawtext=fontfile='{face}':text='连击与累计伤害':fontcolor=0xD1DCF1:fontsize=15:x=w-tw-14:y=12[card{j}]"
        pipeline += (
            f";[bg{j}][card{j}]overlay=x=32:y=32:enable='between(n,{start},{end - 1})'[bg{j + 1}]"
        )
        offset += len(p["frames"])
    return pipeline.replace(f"[bg{len(plans)}]", "[out]")


async def run(folder):
    base = s["read"](folder / "onset.json")
    src = s["read"](folder.parents[5] / (base["source"] + ".json"))
    loc = s["read"](folder.parents[1] / "search.json")
    assert s["sha"](Path(src["path"])) == base["source"] == loc["source"]
    assert s["sha"](folder / "voice.wav") == base["audio"]
    plans = base["plans"]
    out = Path(mkdtemp(dir=folder, prefix="inset-"))
    print(out, flush=True)
    ids = [p["frames"][p["start"]] for p in plans]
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
        args.extend(["-i", str(target)])
    clip = out / "inset.mp4"
    limit = m["MediaOutputLimit"](clip.resolve(), 24 * 1024**2)
    filt = overlay(plans)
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
    asyncio.run(run(Path(sys.argv[1])))
