"""Score same-position text after burning, relative to a second encoding with no subtitles."""

import re
import runpy
import sys
import unicodedata
from pathlib import Path

s = runpy.run_path(str(Path(__file__).with_name("mask-shot-subtitles.py")))
read, sha = s["read"], s["sha"]


def clean(x):
    return unicodedata.normalize("NFKC", x).strip().casefold()


def eligible(row):
    for line in row["readings"]["zh-Hans-CN"]:
        if len(re.findall(r"[\u4e00-\u9fff0-9]", line["text"])) < 2:
            continue
        for w in line["words"]:
            if (
                w["height"] >= 7
                and w["width"] >= 3
                and w["y"] + w["height"] > 325
                and re.search(r"[\u4e00-\u9fff0-9]", w["text"])
            ):
                yield w


def same(a, b):
    return clean(a["text"]) == clean(b["text"]) and all(
        abs(2 * (a[k] - b[k]) + a[dim] - b[dim]) <= 8
        for k, dim in [("x", "width"), ("y", "height")]
    )


def keep(word, row):
    return any(same(word, b) for line in row["readings"]["zh-Hans-CN"] for b in line["words"])


def main(root):
    result = {}
    for game in ("atom", "town"):
        plan = read(root.parents[1] / (game + ".json"))
        outputs = {}
        sources = {}
        for key in ("control", "lane0", "local", "stable"):
            p = root / f"{game}-{key}.json"
            saved = read(p)
            assert saved["receipt"] == sha(root.parent / p.name)
            receipt = read(root.parent / p.name)
            assert receipt["source"] == sha(root.parents[1] / (game + ".json"))
            assert receipt["video"] == sha(root.parent / p.with_suffix(".mp4").name)
            sources[key] = sha(p)
            outputs[key] = {r["frame"]: r for r in saved["rows"]}
        rows = []
        for src in plan["rows"]:
            if src["role"] != "check":
                continue
            frame = src["frame"]
            candidates = {k: m[frame] for k, m in outputs.items()}
            for r in candidates.values():
                assert r["sha"] == sha(root / r["file"])
            baseline = list(eligible(src))
            known = [w for w in baseline if keep(w, candidates["control"])]
            inspections = {}
            for k, r in candidates.items():
                lane = plan["plans"][k]["lanes"][src["line"] - 1] if k != "control" else None
                inspections[k] = dict(
                    lane=lane,
                    over=src["hits"][lane] if lane is not None else 0,
                    image=r["file"],
                    lost=[i for i, w in enumerate(known) if not keep(w, r)],
                )
            rows.append(
                dict(
                    frame=frame,
                    line=src["line"],
                    slot=src["slot"],
                    possible=len(baseline),
                    known=known,
                    readings=inspections,
                )
            )
        print(
            game,
            len(rows),
            sum(bool(r["known"]) for r in rows),
            sum(r["possible"] for r in rows),
            sum(len(r["known"]) for r in rows),
        )
        for k in ("lane0", "local", "stable"):
            print(
                k,
                sum(len(r["readings"][k]["lost"]) for r in rows),
                sum(bool(r["readings"][k]["lost"]) for r in rows),
            )
        result[game] = dict(sources=sources, rows=rows)
    s["s"]["lib"]["save"](root / "retention.json", dict(schemaVersion=1, results=result))


if __name__ == "__main__":
    main(Path(sys.argv[1]))
