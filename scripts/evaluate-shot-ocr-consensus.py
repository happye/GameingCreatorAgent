"""Compare blind-to-value OCR consensus with the historic V03 development probes."""

import json
import re
import runpy
import unicodedata
from collections import Counter
from pathlib import Path

study = runpy.run_path(str(Path(__file__).with_name("score-shot-ocr.py")))


def read_field(row, cx, cy):
    x, y, scale = study["transform"](row)
    found = set()
    names = set()
    for lang in ("en-US", "zh-Hans-CN"):
        for line in row[lang]["lines"]:
            text = unicodedata.normalize("NFKC", line["text"]).replace(" ", "")
            for w in line["words"]:
                px = x + (w["x"] + w["width"] / 2) * scale
                py = y + (w["y"] + w["height"] / 2) * scale
                if abs(px - cx) > max(24, w["width"] * scale / 2 + 7) or abs(py - cy) > 18:
                    continue
                for n in re.findall(r"\d+(?:[.,]\d+)?", unicodedata.normalize("NFKC", w["text"])):
                    found.add(n)
                    m = re.search(r"([\u4e00-\u9fff]+)[×xX]" + re.escape(n) + r"(?!\d)", text)
                    if m:
                        names.add((m.group(1), n))
    return found, names


def decide(readings, minimum):
    # A language disagreement is at most one vote per image variant, never a tie-breaker.
    votes = Counter(v for choices in readings for v in choices)
    if not votes:
        return None
    winner, count = votes.most_common(1)[0]
    return winner if count >= minimum and list(votes.values()).count(count) == 1 else None


def main():
    variants = {
        name: study["load"](name)
        for name in "native small wide compressed bottom hud1 hud2 display1 display2".split()
    }
    parent = [r["parent"] for r in variants["native"]]
    if not all([r["parent"] for r in rows] == parent for rows in variants.values()):
        raise ValueError("image order mismatch")
    for arm, views in (("native", [variants["native"]]), ("consensus", list(variants.values()))):
        results = []
        for i, x, y, truth, label in study["probes"]():
            reads = [read_field(rows[i], x, y) for rows in views]
            minimum = 1 if arm == "native" else 2
            number = decide([r[0] for r in reads], minimum)
            pair = decide([r[1] for r in reads], minimum)
            results.append(dict(i=i, x=x, y=y, number=number, truth=truth, pair=pair, label=label))
        for named in (False, True):
            scores = Counter()
            for r in results:
                if named and not r["label"]:
                    continue
                actual = r["pair"] if named else r["number"]
                expected = (r["label"], r["truth"]) if named else r["truth"]
                scores[
                    "unknown" if actual is None else "correct" if actual == expected else "wrong"
                ] += 1
            print(arm, "name+number" if named else "number", json.dumps(scores, sort_keys=True))


if __name__ == "__main__":
    main()
