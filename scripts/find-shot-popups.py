"""Local scan of bright red floating numbers above game status bars."""

import argparse
import asyncio
import re
import runpy
from pathlib import Path

import av
import numpy as np

lib = runpy.run_path(str(Path(__file__).with_name("index-shot-evidence.py")))
write = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))["write"]


def runs(mask, gap):
    indices = np.flatnonzero(mask)
    if indices.size:
        for block in np.split(indices, np.flatnonzero(np.diff(indices) > gap) + 1):
            yield int(block[0]), int(block[-1]) + 1


def red(a):
    r, g, b = a.transpose(2, 0, 1)
    return (r > 190) & (g < 85) & (b < 112) & (b > 30)


def locate(a):
    # Normalised 1920x1080 view; skip letterboxing and frame borders.
    mask = red(a)
    for y, z in runs(mask.sum(axis=1) >= 10, 3):
        if y < 90 or z > 950 or not 15 <= z - y <= 56:
            continue
        for x, u in runs(mask[y:z].sum(axis=0) >= 4, 15):
            if x < 100 or u > 1820 or not 32 <= u - x <= 180:
                continue
            density = mask[y:z, x:u].mean()
            if not 0.24 < density < 0.91:
                continue
            # Thick black outline separates floating digits from health bars.
            patch = a[y - 5 : z + 5, x - 5 : u + 5]
            if (patch.max(axis=2) < 60).mean() < 0.12:
                continue
            yield [x, y, u, z]


def scan(path, out):
    out.mkdir(exist_ok=False)
    rows = []
    with av.open(str(path)) as s:
        s.streams.video[0].thread_type = "AUTO"
        last = None
        for f in s.decode(video=0):
            if f.pts is None:
                continue
            us = round(f.pts * f.time_base * 1000000)
            if last is not None and us - last < 95000:
                continue
            last = us
            a = f.reformat(width=1920, height=1080, format="rgb24").to_ndarray()
            for x, y, u, z in locate(a):
                mid = (x + u) // 2
                file = out / f"{len(rows)}.png"
                top = y - 20
                write(file, a[top : top + 190, mid - 100 : mid + 100])
                rows.append(
                    dict(us=us, box=[x, y, u, z], origin=[mid - 100, top], sha=lib["digest"](file))
                )
    data = dict(schemaVersion=1, source=lib["digest"](path), name=path.name, rows=rows)
    lib["save"](out / "frames.json", data)
    print(len(rows), "windows", flush=True)
    return data


def status_bar(a):
    r, g, b = a.transpose(2, 0, 1)
    mask = (g > 168) & (r < 145) & (b > 72) & (b < 192)
    # Left edge of the player's green health strip, not the secondary gauge.
    candidates = []
    for y, z in runs(mask[:, 30:73].sum(axis=1) >= 12, 1):
        if y < 65 or z - y < 3 or z - y > 14:
            continue
        for x, u in runs(mask[y:z].sum(axis=0) >= 3, 2):
            if 13 <= x <= 72 and u - x >= 14:
                candidates.append((u - x, x, y, u, z))
    if not candidates:
        return None
    _, x, y, u, z = max(candidates)
    return [x, y, u, z]


def glyphs(mask):
    mono = np.where(mask, 0, 255).astype(np.uint8)
    return np.repeat(np.pad(mono, 10, constant_values=255)[:, :, None], 3, axis=2)


async def observe(out, data):
    from gamingcreator.application.providers import CancellationContext
    from gamingcreator.infrastructure.windows_ocr import WindowsOcrEngine

    files = []
    tasks = []
    rows = []
    for i, item in enumerate(data["rows"]):
        file = out / f"{i}.png"
        if lib["digest"](file) != item["sha"]:
            raise ValueError("Crop changed")
        with av.open(str(file)) as s:
            a = next(s.decode(video=0)).to_ndarray(format="rgb24")
        bar = status_bar(a)
        if not bar:
            continue
        x, y, u, z = bar
        left, top, right, bottom = item["box"]
        width = right - left
        if width < 55 or width > 155 or y < 76:
            continue
        hp = a[y - 20 : y - 1, x + 14 : x + 92]
        box = a[18 : 22 + bottom - top, 98 - width // 2 : 102 + (width + 1) // 2]
        row = dict(index=i, **item, bar=bar)
        rows.append(row)
        for field, mask in [("popup", red(box)), ("health", hp.min(axis=2) > 160)]:
            view = glyphs(mask)
            scale = 4 if field == "health" else 2
            path = out / f"{field}-{i}.png"
            write(path, view.repeat(scale, 0).repeat(scale, 1))
            files.append(path)
            tasks.append((row, field))
    if files:
        result = await WindowsOcrEngine(out).recognize(
            files, ("en-US",), CancellationContext("popup", 300)
        )
        if result.failed:
            raise RuntimeError("OCR unavailable")
        for obs in result.readings:
            row, field = tasks[obs.index]
            raw = " ".join(line.text for line in obs.lines)
            row[field + "Text"] = raw
            text = raw.replace(" ", "")
            row[field] = int(text) if re.fullmatch("[1-9][0-9]{1,4}", text) else None
    lib["save"](
        out / "ocr.json",
        dict(
            schemaVersion=1,
            source=data["source"],
            parent=lib["digest"](out / "frames.json"),
            rows=rows,
        ),
    )
    return rows


def read_pairs(out, settings):
    import subprocess

    args = lib["runner"](settings)
    data = lib["read_verified"](out / "ocr.json")
    rows = data["rows"]
    dest = out / "pairs"
    dest.mkdir(exist_ok=False)
    for start in range(0, len(rows), 5):
        cmd = args.copy()
        prompt = (
            "逐图读数。只看本图绿色血条上方的白色血量和同一角色头顶的大号红色飘字。"
            "不要读其他血条、白色伤害或绿色治疗。重叠看不清或缺失填null。"
            "只输出JSON对象，键是图号，值是[红色飘字整数,白色血量整数]。"
        )
        batch = rows[start : start + 5]
        for j, r in enumerate(batch, 1):
            path = out / f"{r['index']}.png"
            if lib["digest"](path) != r["sha"]:
                raise ValueError("Crop changed")
            cmd.extend(["--image", str(path)])
            prompt += f"\n图{j}<__media__>"
        raw = (
            subprocess.run([*cmd, "-p", prompt], capture_output=True, check=True, timeout=180)
            .stdout.decode("utf8", "replace")
            .strip()
        )
        lib["save"](
            dest / f"{start}.json",
            dict(
                schemaVersion=1,
                parent=lib["digest"](out / "ocr.json"),
                settings=settings,
                prompt=prompt,
                raw=raw,
                indices=[r["index"] for r in batch],
            ),
        )
        print(start, raw[:160], flush=True)


def parse_pair(raw, size):
    import json

    try:
        obj = json.loads(raw)
    except ValueError:
        return [None] * size
    if not isinstance(obj, dict):
        return [None] * size
    values = []
    for i in range(1, size + 1):
        keys = [k for k in (str(i), f"图{i}") if k in obj]
        pair = obj[keys[0]] if len(keys) == 1 else None
        valid = (
            isinstance(pair, list)
            and len(pair) == 2
            and all(type(v) is int and 0 < v < 100000 for v in pair)
        )
        values.append(pair if valid else None)
    return values


def nearby(a, b):
    return all(
        abs((a["origin"][i] + a["bar"][i]) - (b["origin"][i] + b["bar"][i])) <= 125 for i in (0, 1)
    )


def drops(rows):
    # Never count a still-held number twice. Require support on both sides.
    groups = []
    for row in rows:
        if not row["pair"]:
            continue
        prev = groups[-1][-1] if groups else None
        if not prev or not (
            0 < row["us"] - prev["us"] <= 350000
            and row["pair"][1] == prev["pair"][1]
            and nearby(prev, row)
        ):
            groups.append([])
        groups[-1].append(row)
    events = []
    for before, after in zip(groups, groups[1:], strict=False):
        if min(len(before), len(after)) < 2:
            continue
        a, b = before[-1], after[0]
        hit, health = b["pair"]
        if after[1]["pair"] != b["pair"]:
            continue
        if not (0 < b["us"] - a["us"] <= 600000 and nearby(a, b) and a["pair"][1] - health == hit):
            continue
        # Multiple OCR reads disagreeing with either visual field veto the transition.
        if any(
            sum(bool(r.get(key) and r[key] != r["pair"][j]) for r in group) >= 2
            for group in (before, after)
            for j, key in enumerate(("popup", "health"))
        ):
            continue
        events.append(
            dict(
                before=a["pair"][1],
                popup=hit,
                health=health,
                anchorUs=b["us"],
                previousUs=before[-2]["us"],
                followingUs=after[1]["us"],
                support=[r["index"] for r in before + after],
                index=b["index"],
                box=b["box"],
                bar=b["bar"],
                origin=b["origin"],
                image=b["sha"],
            )
        )
    return events


def merge(out):
    path = out / "ocr.json"
    data = lib["read_verified"](path)
    rows = data["rows"]
    receipts = []
    for start in range(0, len(rows), 5):
        part = out / "pairs" / f"{start}.json"
        record = lib["read_verified"](part)
        batch = rows[start : start + 5]
        if record["parent"] != lib["digest"](path) or record["indices"] != [
            r["index"] for r in batch
        ]:
            raise ValueError("Pair input changed")
        receipts.append(lib["digest"](part))
        for r, pair in zip(batch, parse_pair(record["raw"], len(batch)), strict=True):
            r["pair"] = pair
    events = drops(rows)
    report = dict(
        schemaVersion=1,
        source=data["source"],
        parent=lib["digest"](path),
        receipts=receipts,
        rows=rows,
        events=events,
    )
    lib["save"](out / "events.json", report)
    print([(e["anchorUs"], e["before"], e["popup"], e["health"]) for e in events])
    confirmed = {}
    for e in events:
        label = f"飘字{e['popup']}，血量{e['health']}"
        if label in confirmed:
            confirmed[label] = None
            continue
        file = out / f"{e['index']}.png"
        if lib["digest"](file) != e["image"]:
            raise ValueError("Crop changed")
        confirmed[label] = dict(
            tags=[label],
            file=str(file),
            us=e["anchorUs"],
            sha256=e["image"],
            previousUs=e["previousUs"],
            followingUs=e["followingUs"],
        )
    confirmed = {k: v for k, v in confirmed.items() if v}
    lib["save"](
        out / "index.json",
        dict(
            schemaVersion=1,
            focus="*",
            kind="popup",
            labels=list(confirmed),
            parent=lib["digest"](out / "events.json"),
            sources=[dict(sha=data["source"], confirmed=confirmed)],
        ),
    )
    return report


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("source", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("settings", type=Path)
    opts = p.parse_args()
    frames = scan(opts.source, opts.out)
    if asyncio.run(observe(opts.out, frames)):
        read_pairs(opts.out, lib["read_verified"](opts.settings)["settings"])
    merge(opts.out)


if __name__ == "__main__":
    main()
