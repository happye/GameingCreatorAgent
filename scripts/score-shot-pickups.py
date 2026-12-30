"""V03/S01 local calibration labels from manual inspection, never independent acceptance."""

import re
import runpy
import sys
import unicodedata
from html import escape
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("compare-shot-relations.py")))
verified = s["verified"]
lib = s["lib"]
NAMES = {11, 29, 30, 56, 57, 76, 77, 112, 113}
PAIRS = {
    i: ("65", "66") if i in (58, 59) else ("64", "65") for i in (31, 32, 58, 59, 78, 79, 114, 115)
}


def exact_name(text):
    return bool(
        re.search(r"奇想星[×xX*]1(?![0-9])", "".join(unicodedata.normalize("NFKC", text).split()))
    )


def two_digits(r):
    choices = {
        line["text"].strip()
        for line in r["en-US"]["lines"]
        if re.fullmatch(r"[0-9]{2}", line["text"].strip())
    }
    return next(iter(choices)) if len(choices) == 1 else None


def single(xs):
    choices = {x for x in xs if x is not None}
    return next(iter(choices)) if len(choices) == 1 else None


def pair(v, i):
    return tuple(
        single(two_digits(v[side + str(k)][i]) for k in (3, 5)) for side in ("before", "after")
    )


def associate(hits, seen, us):
    out = []
    for i, (a, b) in enumerate(seen):
        if not a or not b or int(b) - int(a) != 1:
            continue
        recent = [j for j in hits if 0 < us[i] - us[j] <= 1500000]
        if not recent:
            continue
        last = max(recent)
        if any(all(seen[k]) and seen[k] != (a, b) for k in range(last + 1, i)):
            continue
        if out and out[-1][0] == last and out[-1][2:] == (a, b):
            continue
        out.append((last, i, a, b))
    return out


def main(folder, *arms):
    root = Path(folder)
    if [Path(a).name.split("-")[0] for a in arms] != ["digits", "original", "shift"]:
        raise ValueError("expected digits, original, shift")
    keys = ("bottom", "fixed", "double", "triple")
    names = {k: verified(root / (k + ".json")) for k in keys}
    base = names["fixed"]
    rows = base["rows"]

    def aligned(d):
        assert d["source"] == base["source"] and d["manifest"] == base["manifest"]
        assert [(r["parent"], r["pts"], r["us"]) for r in d["rows"]] == [
            (r["parent"], r["pts"], r["us"]) for r in rows
        ]
        return d["rows"]

    hits = {}
    for key, doc in names.items():
        found = {
            i
            for i, r in enumerate(aligned(doc))
            if any(exact_name(line["text"]) for line in r["zh-Hans-CN"]["lines"])
        }
        hits[key] = sorted(found)
        print(key, len(found & NAMES), sorted(found - NAMES))
    union = set().union(*hits.values())
    print("union", sorted(union), sorted(union - NAMES))
    report = {}
    for arm in arms:
        p = Path(arm)
        v = {
            q: aligned(verified(p / (q + ".json")))
            for q in ("before3", "before5", "after3", "after5")
        }
        seen = [pair(v, i) for i in range(len(rows))]
        correct = [i for i, pred in enumerate(seen) if PAIRS.get(i) == pred]
        errors = [i for i, pred in enumerate(seen) if all(pred) and PAIRS.get(i) != pred]
        links = associate(union, seen, [r["us"] for r in rows])
        report[p.name] = dict(seen=seen, correct=correct, errors=errors, links=links)
        print(p.name, correct, errors, links)
    page = [
        """<!doctype html><meta charset=utf-8><title>拾取与计数</title>
 <style>body{margin:2em auto;max-width:1024px;font:17px/1.7 system-ui;background:#eff3f8;color:#16384a}article{background:white;padding:16px;border-radius:14px;margin:15px 0}img{max-width:100%}strong{color:#076758}summary{cursor:pointer}</style><h1>拾取与计数</h1>
 <p>按半秒抽帧，先看物品与数量，再看左右计数。横线表示未读到或读数冲突。这里只校准这一条录像。只有相差 1 的两端读数才和前 1.5 秒的 ×1 提示关联，原始错读照常显示。计数的方向仍需看原图。</p>"""
    ]
    for i, r in enumerate(rows):
        if i not in union | NAMES | set(PAIRS) and not any(
            all(v["seen"][i]) for v in report.values()
        ):
            continue
        image = root / "fixed" / f"{i + 1:03}.jpg"
        assert lib["sha"](image) == r["sha"]
        page.append(
            f'<article><strong>采样 {i} · {r["us"] / 1e6:.3f} 秒</strong><br><img src="fixed/{i + 1:03}.jpg" alt="左下角原始裁区"><br>'
        )
        if i in union:
            page.append("已读到奇想星 ×1<br>")
        for label, arm in zip(
            ("历史截图", "原片初始裁区", "原片调整裁区"), report.values(), strict=True
        ):
            a, b = arm["seen"][i]
            page.append(f"{label}　左 {a or '—'}　右 {b or '—'}<br>")
        page.append("<details><summary>展开物品名的四组中文识别结果</summary>")
        for k, v in names.items():
            text = " / ".join(line["text"] for line in v["rows"][i]["zh-Hans-CN"]["lines"])
            page.append(f"{k}　{escape(text)}<br>")
        page.append("</details></article>")
    (root / "index.html").write_text("".join(page), encoding="utf8")
    lib["save"](
        root / "scores.json",
        dict(
            schemaVersion=1,
            source=base["source"],
            manifest=base["manifest"],
            nameFrames=sorted(NAMES),
            targets=PAIRS,
            hits=hits,
            report=report,
        ),
    )


if __name__ == "__main__":
    main(*sys.argv[1:])
