"""V03 development probes from visual inspection. Never use as blind labels."""

import hashlib
import json
import re
import unicodedata
from pathlib import Path
from statistics import median

W = Path(".cache/scratch/shot95/v03")


# pixel centres on original images. Only selected readable fields.
def probes():
    out = []
    for i, (left, top, a, b, c) in enumerate(
        [
            (684, 135, "139", "43", "11.31"),
            (688, 158, "147", "45", "11.59"),
            (679, 190, "139", "43", "11.34"),
            (591, 210, "152", "47", "11.77"),
        ],
        99,
    ):
        out.extend(
            [
                (i, left + 20, top + 5, a, ""),
                (i, left + 20, top + 95, b, ""),
                (i, left + 116, top, c, ""),
            ]
        )
    out.extend([(135, 140, 496, "1", "无畏战斗心得"), (135, 126, 539, "100", "噗灵")])
    for i in (148, 149):
        out.extend(
            [(i, 75, 412, "64", ""), (i, 134, 412, "65", ""), (i, 146, 454, "1", "心碎补丁")]
        )
    for i in (148, 149, 150):
        out.extend([(i, 146, 496, "1", "纯真丝线"), (i, 174, 539, "1", "无畏战斗心得")])
    return out


def transform(row):
    x = row.get("x", 0)
    width = 640 if x or row["y"] == 360 else 1280
    return x, row["y"], width / row["en-US"]["width"]


def check(row, probe):
    _, cx, cy, value, label = probe
    x, y, scale = transform(row)
    seen = set()
    found = False
    complete = False
    heights = []
    for lng in ("en-US", "zh-Hans-CN"):
        for line in row[lng]["lines"]:
            text = unicodedata.normalize("NFKC", line["text"]).replace(" ", "").replace("x", "×")
            for word in line["words"]:
                px = x + (word["x"] + word["width"] / 2) * scale
                py = y + (word["y"] + word["height"] / 2) * scale
                if abs(px - cx) > max(24, word["width"] * scale / 2 + 7) or abs(py - cy) > 18:
                    continue
                tokens = re.findall(
                    r"[0-9]+(?:[.,][0-9]+)?", unicodedata.normalize("NFKC", word["text"])
                )
                seen.update(tokens)
                if value in tokens:
                    heights.append(word["height"])
                    found = True
                    if label and label + "×" + value in text:
                        complete = True
    return dict(value=found, attributed=complete, other=sorted(seen - {value}), heights=heights)


def load(name):
    p = W / (name + ".json")
    assert hashlib.sha256(p.read_bytes()).hexdigest() == p.with_suffix(".json.sha256").read_text()
    return json.loads(p.read_bytes())["rows"]


def main():
    data = {p.stem: load(p.stem) for p in W.glob("*.json") if not p.name.startswith("ocr-request")}
    parent = [r["parent"] for r in data["native"]]
    assert all([r["parent"] for r in rows] == parent for rows in data.values())
    # Known panel location per recording, chosen after viewing. No per-frame targeting.
    for scale in (1, 2):
        data[f"panel{scale}"] = [
            data[("display" if i // 45 == 2 else "hud") + str(scale)][i] for i in range(180)
        ]
    plans = {
        n: [[n] for _ in range(180)]
        for n in ("native", "wide", "small", "compressed", "bottom", "panel1", "panel2")
    }
    for scale in (1, 2):
        p = "panel" + str(scale)
        plans[p + "Swap"] = [
            (["wide", p] if i % 45 % 2 == 0 else []) if i % 45 < 44 else ["wide"]
            for i in range(180)
        ]
        plans[p + "Plus"] = [["wide", p] for _ in range(180)]
    results = {}
    for name, plan in plans.items():
        scores = []
        for probe in probes():
            i = probe[0]
            checks = [check(data[n][i], probe) for n in plan[i]]
            scores.append(
                dict(
                    probe=probe,
                    match=any(c["value"] for c in checks),
                    full=any(c["attributed"] for c in checks),
                    conflict=any(c["other"] for c in checks),
                    checks=checks,
                )
            )
        heights = [h for s in scores for c in s["checks"] for h in c["heights"]]
        stats = dict(
            images=sum(map(len, plan)),
            bytes=sum(data[n][i]["bytes"] for i, ns in enumerate(plan) for n in ns),
            match=sum(s["match"] for s in scores),
            full=sum(s["full"] for s in scores),
            conflict=sum(s["conflict"] for s in scores),
            boxHeight=median(heights) if heights else None,
        )
        print(name, *stats.values())
        results[name] = dict(stats=stats, scores=scores)
    raw = json.dumps(dict(version=1, results=results), ensure_ascii=False).encode()
    (W.parent / "v03-results.json").write_bytes(raw)
    (W.parent / "v03-results.json.sha256").write_text(
        hashlib.sha256(raw).hexdigest(), encoding="ascii"
    )


if __name__ == "__main__":
    main()
