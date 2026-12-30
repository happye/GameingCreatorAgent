"""Re-read real renders at mapped source timestamps. No projection across cut boundaries."""

import asyncio
import json
import runpy
import sys
from fractions import Fraction
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

from gamingcreator.application.providers import CancellationContext
from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

hud = runpy.run_path(str(Path(__file__).with_name("locate-shot-hud.py")))
score = hud["script"]("score-shot-pickups")
lib = hud["lib"]
sha = lib["sha"]
verified = hud["verified"]


def read(p):
    return json.loads(p.read_bytes())


JOB = "c3d1817f52f04691a4971d69d9743812"


def inputs(draft):
    job = Path(".cache/workspace/creations/jobs") / JOB
    v = job / "result/video.mp4"
    rec = read(v.parent / "receipt.json")
    assert rec["jobId"] == JOB and rec["status"] == "completed" and sha(v) == rec["files"][v.name]
    obs = draft.parents[1] / "observations/black22-nikki-plan.json"
    version = read(draft.parents[1] / "auto1218/clean22-nikki-version.json")
    cr = job.parent / version["jobId"] / "result/receipt.json"
    request = read(job / "request.json")
    assert (
        request["request"]["revisionJobId"] == version["jobId"]
        and sha(cr) == request["parentReceiptSha256"]
        and rec["requestDigest"] == request["digest"]
    )
    selection = job / "selection/receipt.json"
    assert sha(selection) == rec["creationReceiptSha256"]
    path = cr.parent / "edit-decision.json"
    assert sha(path) == read(cr)["files"][path.name]
    segments = read(path)["segments"]
    actual = selection.parent / path.name
    assert (
        sha(actual) == read(selection)["files"][path.name] and read(actual)["segments"] == segments
    )
    b = verified(draft / "drafts.json")["games"]["nikki"]
    assert b["receipt"] == rec["narration"]["selection"]["receiptSha256"]
    old = []
    new = []
    for i, (h, r, line) in enumerate(zip(segments, read(obs)["rows"], b["lines"], strict=True), 1):
        assert (
            h["speed"] == {"numerator": 1, "denominator": 1} and h["transitionIn"]["type"] == "cut"
        )
        assert all(h[k] == x for k, x in r["choice"]["clip"].items())
        assert (
            h["outputStartFrame"] == line["offset"]
            and h["outputFrames"] == line["frames"]
            and r["text"] == line["text"]
        )
        info = dict(line=i, offset=line["offset"], frames=line["frames"])
        old.append(dict(**info, clip=h))
        hit = line["B"]["pick"]
        new.append(dict(**info, clip=hit and hit["clip"]))
    report = verified(draft / "nikki.json")
    assert (
        sha(draft / "nikki.mp4") == report["video"]
        and sha(draft / "drafts.json") == report["input"]
    )
    return {"history": (v, old), "draft": (draft / "nikki.mp4", new)}


def mapping(lines, source, rows):
    result = {}
    for line in lines:
        c = line["clip"]
        if not c or c["sourceSha256"] != source:
            continue
        for i, row in enumerate(rows):
            if c["startUs"] <= row["us"] < c["endUs"]:
                delta = round((row["us"] - c["startUs"]) * 30 / 1000000)
                pos = line["offset"] + min(delta, line["frames"] - 1)
                assert pos not in result
                result[pos] = (line["line"], i)
    return result


def write(img, path):
    f = av.VideoFrame.from_ndarray(np.ascontiguousarray(img), format="gray")
    enc = av.CodecContext.create("mjpeg", "w")
    enc.width = f.width
    enc.height = f.height
    enc.pix_fmt = "yuvj420p"
    enc.time_base = Fraction(1, 30)
    path.write_bytes(bytes(enc.encode(f.reformat(format="yuvj420p"))[0]))


def crops(frame, x, y):
    im = frame.to_ndarray(width=1920, height=1080, format="gray")
    x *= 3
    y *= 3
    if not 45 <= x <= 1670 or not 45 <= y <= 1030:
        return {}

    def resized(a, scale):
        f = av.VideoFrame.from_ndarray(np.ascontiguousarray(a), format="gray")
        return f.to_ndarray(width=f.width * scale, height=f.height * scale, format="gray")

    result = {"line": resized(im[y - 34 : y + 42, x - 38 : x + 235], 2)}
    for side, dx in (("left", 28), ("right", 114)):
        for scale in (3, 5):
            roi = resized(im[y - 6 : y + 22, x + dx : x + dx + 36], scale)
            enhanced = 255 - np.clip((roi.astype(float) - 128) * 2 + 128 - 61, 0, 255)
            result[side + str(scale)] = np.pad(enhanced.astype(np.uint8), 20, constant_values=255)
    return result


async def measure(folder, patch, inputs):
    out = Path(mkdtemp(dir=folder, prefix="readback-"))
    print(out, flush=True)
    rows = []
    paths = []
    labels = []
    for key, (path, frames) in inputs.items():
        with av.open(str(path)) as src:
            found = set()
            for j, f in enumerate(src.decode(video=0)):
                if j not in frames:
                    continue
                assert (
                    f.pts - (src.streams.video[0].start_time or 0)
                ) * f.time_base * src.streams.video[0].average_rate == j
                found.add(j)
                line, index = frames[j]
                loc = hud["locate"](hud["pixels"](f), patch)
                row = dict(video=key, line=line, index=index, frame=j, **loc, ocr={})
                if loc["score"] >= 0.90:
                    for label, img in crops(f, loc["x"], loc["y"]).items():
                        p = out / f"{key}-{line}-{index}-{label}.jpg"
                        write(img, p)
                        paths.append(p)
                        labels.append((row, label))
                rows.append(row)
            assert found == frames.keys()
        print(key, len(found), flush=True)
    engine = WindowsOcrEngine(out)
    for start in range(0, len(paths), 140):
        chunk = paths[start : start + 140]
        result = await engine.recognize(
            chunk, ("en-US", "zh-Hans-CN"), CancellationContext("readback", 300)
        )
        assert not result.failed and len(result.readings) == 2 * len(chunk)
        for r in result.readings:
            row, label = labels[start + r.index]
            row["ocr"].setdefault(label, {})[r.language] = [line.text for line in r.lines]
    for r in rows:
        r["name"] = any(
            score["exact_name"](v) for v in r["ocr"].get("line", {}).get("zh-Hans-CN", [])
        )
        for side in ("left", "right"):
            texts = [
                text.strip()
                for k, o in r["ocr"].items()
                if k.startswith(side)
                for text in o["en-US"]
                if len(text.strip()) == 2 and text.strip().isascii() and text.strip().isdigit()
            ]
            r[side] = score["single"](texts)
        if len(rows) < 50 and r["line"] in (16, 31) and r["score"] > 0.8:
            print(r["video"], r["line"], r["index"], r["score"], r["name"], r["left"], r["right"])
    lib["save"](
        out / "readback.json",
        dict(
            schemaVersion=1,
            inputs={k: sha(x[0]) for k, x in inputs.items()},
            locations=sha(folder / "locations.json"),
            rows=rows,
        ),
    )

    return out


def main(folder, draft=None):
    data = verified(folder / "locations.json")
    mf, m = hud["evidence"](folder.parent)
    i, x, y = data["seed"]
    path = mf.parent / m["images"][i]["path"]
    assert sha(path) == m["images"][i]["sha256"]
    patch = hud["template"](hud["gray"](path), x, y)
    if draft is None:
        p = Path(m["media"]["sourcePath"])
        assert sha(p) == data["source"]
        with av.open(str(p)) as con:
            assert [f.pts for n, f in enumerate(con.decode(video=0)) if n % 30 == 0] == [
                row["pts"] for row in data["rows"]
            ]
        return asyncio.run(
            measure(
                folder, patch, {"source": (p, {n * 30: (0, n) for n in range(len(data["rows"]))})}
            )
        )
    files = {
        k: (p, mapping(lines, data["source"], data["rows"]))
        for k, (p, lines) in inputs(draft).items()
    }
    asyncio.run(measure(folder, patch, files))


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
