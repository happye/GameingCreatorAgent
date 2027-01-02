"""Locate potential pickup panels from OCR; reread source pixels without expected strings."""

import argparse
import json
import re
import runpy
import subprocess
import unicodedata
from pathlib import Path

lib = runpy.run_path(str(Path(__file__).with_name("index-shot-evidence.py")))
study = runpy.run_path(str(Path(__file__).with_name("score-shot-ocr.py")))
PROMPT = """只读图中获得道具的每一行。仅抄写同一行明确出现的中文物品名与乘号右侧阿拉伯整数，不猜测、不要序号、不要把等级或进度当奖励。只输出JSON对象，键为原图名称，值为阿拉伯整数。看不清或没有奖励就返回{}。<__media__>"""


def panel(rows, width, height):
    candidates = []
    for row in rows:
        x, y, scale = (0, 0, 1) if row.get("native") else study["transform"](row)
        for line in row["zh-Hans-CN"]["lines"]:
            text = unicodedata.normalize("NFKC", line["text"]).replace(" ", "")
            if len(re.findall("[一-鿿]", text)) < 2 or not re.search(r"\d", text):
                continue
            words = line["words"]
            candidates.append(
                (x + min(w["x"] for w in words) * scale, y + min(w["y"] for w in words) * scale)
            )
    if not candidates:
        return None

    def nearby(point):
        return [p for p in candidates if abs(p[0] - point[0]) < 100 and abs(p[1] - point[1]) < 150]

    cluster = max(map(nearby, candidates), key=len)
    x0, y0 = map(min, zip(*cluster, strict=True))
    return max(0, min(width - 380, int(x0) - 50)), max(0, min(height - 260, int(y0) - 100))


def parse(raw):
    try:
        obj = json.loads(raw[raw.index("{") : raw.rindex("}") + 1], object_pairs_hook=list)
        return {
            k: v
            for k, v in obj
            if isinstance(k, str)
            and re.fullmatch("[一-鿿]{2,24}", k)
            and type(v) is int
            and v > 0
            and sum(key == k for key, _ in obj) == 1
        }
    except (TypeError, ValueError):
        return {}


async def fresh_images(manifest, offset, limit, out):
    from dataclasses import asdict

    from gamingcreator.application.providers import CancellationContext
    from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

    data = json.loads(manifest.read_bytes())
    images = data["images"][offset : offset + limit]
    paths = []
    for entry in images:
        path = (manifest.parent / entry["path"]).resolve()
        if (
            not path.is_relative_to(manifest.parent.resolve())
            or lib["digest"](path) != entry["sha256"]
        ):
            raise ValueError("Invalid source frame")
        paths.append(path)
    if not paths:
        raise ValueError("No input frames")
    batch = await WindowsOcrEngine(out).recognize(
        paths, ("zh-Hans-CN",), CancellationContext("pickup", 900)
    )
    if batch.failed or len(batch.readings) != len(paths):
        raise ValueError("Missing OCR results")
    records = []
    for item in batch.readings:
        entry = images[item.index]
        if item.width < 380 or item.height < 260:
            raise ValueError("Frame too small")
        records.append(
            dict(
                native=True,
                parent=entry["sha256"],
                source=data["media"]["sha256"],
                time=entry["sourceUs"],
                path=entry["path"],
                frameIndex=offset + item.index,
                **{"zh-Hans-CN": asdict(item)},
            )
        )
    lib["save"](out / "ocr.json", dict(schemaVersion=1, rows=records))
    return images, [records]


def literal_pairs(lines):
    result = {}
    for raw in lines:
        text = re.sub(r"\s+", "", unicodedata.normalize("NFKC", raw))
        hit = re.search(r"([一-鿿]{2,24})[×*xX]([0-9]+)$", text)
        if hit:
            result.setdefault(hit[1], set()).add(int(hit[2]))
    return result


def corroborate(predictions, lines):
    pairs = literal_pairs(lines)
    return {name: count for name, count in predictions.items() if pairs.get(name) == {count}}


async def verify_panels(out, views, results):
    from gamingcreator.application.providers import CancellationContext
    from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

    if not results:
        return
    files = [out / (str(r["index"]) + ".png") for r in results]
    if any(lib["digest"](path) != r["sha"] for path, r in zip(files, results, strict=True)):
        raise ValueError("Panel changed")
    batch = await WindowsOcrEngine(out).recognize(
        files, ("zh-Hans-CN",), CancellationContext("pickup-check", 900)
    )
    for item in batch.readings:
        result = results[item.index]
        x, y = result["region"]
        lines = [line.text for line in item.lines]
        for view in views:
            row = view.get((result["frame"], result["time"]))
            if not row:
                continue
            dx, dy, scale = (0, 0, 1) if row.get("native") else study["transform"](row)
            for line in row["zh-Hans-CN"]["lines"]:
                if line["words"] and all(
                    x <= dx + (w["x"] + w["width"] / 2) * scale < x + 380
                    and y <= dy + (w["y"] + w["height"] / 2) * scale < y + 260
                    for w in line["words"]
                ):
                    lines.append(line["text"])
        result["reads"] = lines
        result["confirmed"] = corroborate(result["items"], lines)
        result["pending"] = {
            k: v for k, v in result["items"].items() if k not in result["confirmed"]
        }


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("settings", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("--manifest", type=Path)
    p.add_argument("--verify-saved", action="store_true")
    p.add_argument("--offset", type=int, default=0)
    p.add_argument("--limit", type=int, default=45)
    opts = p.parse_args()
    settings = lib["read_verified"](opts.settings)["settings"]
    args = lib["runner"](settings)
    if not opts.verify_saved:
        opts.out.mkdir(exist_ok=False)
    elif opts.manifest:
        p.error("--verify-saved is only for the archived calibration set")
    if opts.manifest:
        import asyncio

        manifest = opts.manifest
        images, views = asyncio.run(fresh_images(manifest, opts.offset, opts.limit, opts.out))
    else:
        views = [
            study["load"](k)
            for k in (
                "native",
                "small",
                "wide",
                "compressed",
                "bottom",
                "hud1",
                "hud2",
                "display1",
                "display2",
            )
        ]
        manifest = Path(
            json.loads(Path(".cache/scratch/observations/cuts.json").read_bytes())["aa2e576"][
                "manifest"
            ]
        )
        images = json.loads(manifest.read_bytes())["images"][:45]
    lookup = {i["sha256"]: i for i in images}
    results = []
    if opts.verify_saved:
        prior = lib["read_verified"](opts.out / "results.json")
        if prior["settings"] != settings or prior["prompt"] != PROMPT:
            raise ValueError("Different recognition settings")
        results = prior["rows"]
    for i, rows in enumerate([] if opts.verify_saved else zip(*views, strict=True)):
        row = rows[0]
        if row["parent"] not in lookup:
            continue
        if any(r["parent"] != row["parent"] for r in rows):
            raise ValueError("unrelated images")
        src = manifest.parent / lookup[row["parent"]]["path"]
        if lib["digest"](src) != row["parent"]:
            raise ValueError("source changed")
        if opts.manifest:
            i = row["frameIndex"]
        point = panel(rows, row["zh-Hans-CN"]["width"], row["zh-Hans-CN"]["height"])
        if not point:
            continue
        x, y = point
        crop = opts.out / f"{i}.png"
        subprocess.run(
            [
                ".tools/ffmpeg/bin/ffmpeg.exe",
                "-v",
                "error",
                "-i",
                str(src),
                "-vf",
                f"crop=380:260:{x}:{y},scale=1140:780:flags=lanczos",
                "-frames:v",
                "1",
                str(crop),
            ],
            check=True,
        )
        result = subprocess.run(
            [*args, "--image", str(crop), "-p", PROMPT],
            capture_output=True,
            timeout=180,
            check=True,
        )
        raw = result.stdout.decode("utf8", "replace").strip()
        pred = parse(raw)
        results.append(
            dict(
                index=i,
                source=row["source"],
                time=row["time"],
                frame=row["parent"],
                region=point,
                sha=lib["digest"](crop),
                raw=raw,
                items=pred,
            )
        )
        print(i, point, pred, flush=True)
    if not opts.verify_saved:
        lib["save"](
            opts.out / "results.json",
            dict(schemaVersion=1, settings=settings, prompt=PROMPT, rows=results),
        )
    import asyncio

    by_frame = [{(row["parent"], row["time"]): row for row in view} for view in views]
    asyncio.run(verify_panels(opts.out, by_frame, results))
    lib["save"](
        opts.out / "verified.json",
        dict(schemaVersion=1, parent=lib["digest"](opts.out / "results.json"), rows=results),
    )
    if opts.manifest:
        print("frames and proposed panels", len(images), len(results))
        return
    probes = [(i, label, int(value)) for i, _, _, value, label in study["probes"]() if label]
    detected = {(r["index"], k): v for r in results for k, v in r.get("confirmed", {}).items()}
    print(
        "correct/wrong/unknown",
        sum(detected.get((i, k)) == v for i, k, v in probes),
        sum((i, k) in detected and detected[i, k] != v for i, k, v in probes),
        sum((i, k) not in detected for i, k, v in probes),
    )


if __name__ == "__main__":
    main()
