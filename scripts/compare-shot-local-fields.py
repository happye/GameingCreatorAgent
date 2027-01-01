"""Offline V03 paired-field study. No server, no paid inputs, no expected values in prompts."""

import json
import re
import runpy
import subprocess
import sys
import time
from pathlib import Path
from tempfile import mkdtemp

import av
import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))
# Locked before local model runs. Occluded digits are omitted from the accuracy denominator.
LABELS = {
    380: None,
    383: 4,
    395: 5,
    411: 5,
    417: 6,
    422: 6,
    425: 6,
    432: 6,
    435: 6,
    442: 6,
    450: 7,
    541: None,
    543: 3,
    546: 4,
    549: 5,
    554: 5,
    561: 5,
    570: 5,
    578: 9,
    579: None,
    580: 9,
    581: 11,
    582: None,
    584: 11,
    585: None,
    586: 12,
    589: 12,
    591: 12,
    593: 12,
    598: 12,
}
PROMPT = "逐图抄写游戏界面中 COMBO 的连击次数和 DAMAGE 的伤害值。只取对应行名右侧的整数，不取其他飘字。每张图独立读取，禁止根据相邻图片补数。行名不存在或数字无法辨认则相应字段写 null。只输出 JSON 数组，按输入顺序每图一项，每项仅有 id、combo、damage 三个键，id 为图号字符串。"


def margins(records):
    """Recheck the edge of stable UI runs using their coordinates, never their digits."""
    loc = {int(i): v for i, v in records.items()}
    positions = {i: (v["x"], v["y"]) for i, v in loc.items() if v["score"] >= 0.5}
    choices = {}
    for i, xy in positions.items():
        for direction in (-1, 1):
            if positions.get(i + direction) == xy:
                continue
            if not all(positions.get(i - j * direction) == xy for j in range(1, 3)):
                continue
            j = i + direction
            while j in loc and abs(loc[i]["us"] - loc[j]["us"]) <= 250_000:
                if positions.get(j) == xy:
                    break
                distance = abs(loc[i]["us"] - loc[j]["us"])
                if j not in choices or distance < choices[j]["distanceUs"]:
                    choices[j] = dict(x=xy[0], y=xy[1], anchor=i, distanceUs=distance)
                j += direction
    return choices


def prepare(root, reference=None, automatic=False, edge=False):
    loc = s["read"](root.parent / "search.json")
    r = s["read"](root / "numbers.json")
    assert r["parent"] == s["sha"](root.parent / "search.json")
    out = Path(mkdtemp(dir=root, prefix="vision-"))
    print(out, flush=True)
    frames = {}
    if edge:
        extra = margins(loc["records"])
        damage = dict.fromkeys(extra)
        blank = set()
    elif automatic:
        damage = {int(i): None for i, v in r["records"].items() if v["value"] is None}
        blank = set()
    elif reference:
        bound = s["read"](reference / "bind.json")
        assert bound["parent"] == s["sha"](root.parents[2] / "fields.json")
        damage = {
            int(i): v
            for g in bound["references"].values()
            for i, v in g.items()
            if int(i) > 326 and r["records"].get(i, {}).get("value") is None
        }
        assert len(damage) == 56
        blank = {750, 885, 1020, 1470}
        assert blank <= set(bound["absent"])
    else:
        damage = {i: r["records"][str(i)]["value"] for i in LABELS}
        blank = {330, 600, 930, 960, 1110, 1650}
    for i, im in s["frames"](
        root.parent.parents[3],
        loc["source"],
        set(damage) | blank,
        1920,
        1080,
        None,
    ):
        x, y = 414 - 24, 388 - 78
        if automatic or edge:
            a = extra[i] if edge else loc["records"][str(i)]
            x = min(1920 - 330, max(0, a["x"] - 24))
            y = min(1080 - 130, max(0, a["y"] - 78))
        elif i in LABELS:
            a = loc["records"][str(i)]
            assert (x, y) == (a["x"] - 24, a["y"] - 78)
        roi = np.ascontiguousarray(im[y : y + 130, x : x + 330])
        images = {}
        for name, img in [
            (
                "full",
                av.VideoFrame.from_ndarray(im, format="rgb24").to_ndarray(
                    width=1280, height=720, format="rgb24"
                ),
            ),
            ("crop", roi),
            (
                "large",
                av.VideoFrame.from_ndarray(roi, format="rgb24").to_ndarray(
                    width=660, height=260, format="rgb24"
                ),
            ),
        ]:
            path = out / f"{name}-{i}.png"
            s["write"](path, img)
            images[name] = s["sha"](path)
        frames[i] = dict(
            images=images,
            combo=LABELS.get(i),
            damage=damage.get(i),
            absent=i in blank,
        )
        if automatic or edge:
            frames[i].update(combo=None, absent=None, xy=[x, y])
        if edge:
            frames[i]["anchor"] = extra[i]
    assert set(frames) == set(damage) | blank
    s["s"]["lib"]["save"](
        out / "inputs.json",
        dict(
            schemaVersion=1,
            source=loc["source"],
            reference=s["sha"](reference / "bind.json") if reference else None,
            numbers=s["sha"](root / "numbers.json"),
            frames=frames,
        ),
    )


def parse(text, ids, allow_digits=False):
    try:
        rows = json.loads(re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", text))
        if type(rows) is not list or len(rows) != len(ids):
            return None
        for j, r in enumerate(rows):
            if not isinstance(r, dict) or set(r) != {"id", "combo", "damage"} or r["id"] != f"f{j}":
                return None
            for k in ("combo", "damage"):
                if allow_digits and isinstance(r[k], str) and re.fullmatch(r"0|[1-9][0-9]*", r[k]):
                    r[k] = int(r[k])
            if not all(r[k] is None or type(r[k]) is int for k in ("combo", "damage")):
                return None
        return rows
    except ValueError:
        return None


def batches(frames, batch, reverse=False):
    ids = sorted(map(int, frames))
    pos = [i for i in ids if not frames[str(i)]["absent"]]
    neg = [i for i in ids if frames[str(i)]["absent"]]
    ordered = [i for j, n in enumerate(neg) for i in [*pos[j :: len(neg)], n]]
    if not neg:
        ordered = ids
    for start in range(0, len(ids), batch):
        selected = ordered[start : start + batch]
        yield start, selected[::-1] if reverse else selected


def run(root, size, forms, batch, groups, order="forward", *, instruction=PROMPT, parser=parse):
    assert order in ("forward", "reverse")
    data = s["read"](root / "inputs.json")
    (folder,) = Path(".cache/models").glob("qwen3-vl-" + size + "-*")
    exe = Path(".tools/llama-b13335-vulkan/llama-mtmd-cli.exe")
    (model,) = folder.glob("Qwen*.gguf")
    (mm,) = folder.glob("mmproj*.gguf")
    identity = dict(
        model=s["sha"](model),
        mmproj=s["sha"](mm),
        exe=s["sha"](exe),
        folder=folder.name,
        inputs=s["sha"](root / "inputs.json"),
    )
    args = [
        exe,
        "--offline",
        "-m",
        model,
        "--mmproj",
        mm,
        "-ngl",
        "99",
        "-c",
        "8192",
        "--image-max-tokens",
        "256",
        "--temp",
        "0",
        "--seed",
        "42",
        "-n",
        "360",
        "--perf",
    ]
    prefix = "" if order == "forward" else "reverse-"
    for start, selected in batches(data["frames"], batch, order == "reverse"):
        if start >= groups * batch:
            break
        for form in forms.split(","):
            path = root / f"{prefix}{size}-{form}-{batch}-{start}.json"
            prompt = instruction
            images = []
            for j, i in enumerate(selected):
                p = root / f"{form}-{i}.png"
                assert s["sha"](p) == data["frames"][str(i)]["images"][form]
                images.extend(["--image", p])
                prompt += f"\nf{j}<__media__>"
            settings = dict(
                **identity, ids=selected, prompt=prompt, form=form, args=list(map(str, args))
            )
            if path.exists():
                assert s["read"](path)["settings"] == settings
                continue
            t = time.perf_counter()
            result = subprocess.run(
                [*args, *images, "-p", prompt], capture_output=True, timeout=150
            )
            text = result.stdout.decode("utf8", "replace").strip()
            if result.returncode or not text:
                raise RuntimeError(result.stderr.decode("utf8", "replace")[-900:])
            parsed = parser(text, selected)
            elapsed = time.perf_counter() - t
            s["s"]["lib"]["save"](
                path,
                dict(
                    schemaVersion=1,
                    settings=settings,
                    raw=text,
                    rows=parsed,
                    seconds=elapsed,
                    perf=result.stderr.decode("utf8", "replace")[-1800:],
                ),
            )
            print(path.name, round(elapsed, 2), bool(parsed), text[:94], flush=True)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[2] == "--edge":
        prepare(Path(sys.argv[1]), edge=True)
    elif len(sys.argv) == 3 and sys.argv[2] == "--auto":
        prepare(Path(sys.argv[1]), automatic=True)
    elif len(sys.argv) in (2, 3):
        prepare(*map(Path, sys.argv[1:]))
    else:
        run(
            Path(sys.argv[1]),
            sys.argv[2],
            sys.argv[3],
            int(sys.argv[4]),
            int(sys.argv[5]),
            *sys.argv[6:],
        )
