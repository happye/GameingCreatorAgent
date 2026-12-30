"""S01 offline quantity audit. Mark leads for review without changing any candidate."""

import re
import runpy
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from tempfile import mkdtemp

from gamingcreator.application.observation_assertions import clauses, denied

s = runpy.run_path(str(Path(__file__).with_name("review-shot-drafts.py")))
lib = runpy.run_path(str(Path(__file__).with_name("probe-shot-library.py")))
DIGITS = "零一二三四五六七八九"
TOKEN = r"(?<![0-9.点零一两二三四五六七八九十百千])(?:[0-9]{1,2}|[一两二三四五六七八九]?十[一二三四五六七八九]?|[一两二三四五六七八九])(?![0-9.点零一两二三四五六七八九十百千])"
ITEM = re.compile(
    f"(?P<number>{TOKEN})(?P<unit>个|种|格|人)(?:的)?(?P<object>部位|章节|能力|血|形态|维度|玩家|角色)?"
)


def number(x):
    x = x.replace("两", "二")
    if x.isdecimal():
        return int(x)
    if "十" in x:
        a, b = x.split("十")
        return 10 * DIGITS.index(a or "一") + DIGITS.index(b or "零")
    return DIGITS.index(x)


def normalize(x):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", x))


def claims(text):
    out = []
    for m in ITEM.finditer(normalize(text)):
        prefix = normalize(text)[: m.start()]
        if prefix.endswith("第") or re.search(
            r"(?:没有|不存在|找不到|不会有|不超过|至少|最多|不足|约)[^，。；！？]{0,10}$", prefix
        ):
            continue
        if m["unit"] == "人" and normalize(text)[m.end() :].startswith(("生", "物", "称")):
            continue
        value = number(m["number"])
        if value == 1 and m["unit"] != "格":
            continue
        if m["unit"] != "人" and not m["object"]:
            continue
        out.append(
            dict(
                value=value,
                unit=m["unit"],
                object=m["object"] or "人",
                mention=m[0].removesuffix("的"),
            )
        )
    return out


def audit(req, facts):
    best = 0
    quote = ""
    for f in facts:
        for c in clauses(normalize(f)):
            for m in re.finditer(TOKEN, c):
                if number(m[0]) != req["value"]:
                    continue
                if m.start() and c[m.start() - 1] in "同统唯万第fF":
                    continue
                suffix = c[m.end() :]
                unit = req["unit"]
                has_unit = suffix.startswith(unit)
                obj = req["object"]
                bound = has_unit and (
                    (obj == "人" and not suffix.startswith(("人生", "人物", "人称")))
                    or suffix[len(unit) :].removeprefix("的").startswith(obj)
                )
                end = m.end() + (len(unit) if has_unit else 0)
                if denied(c, m.start(), end) or re.search(
                    "约|大约|至少|最多|超过|不足|不到|不少于|不超过|第|上限",
                    c[max(0, m.start() - 4) : m.start()],
                ):
                    continue
                grade = 1 + int(has_unit) + int(bound)
                if grade > best:
                    best = grade
                    quote = c
    return dict(level=best, quote=quote)


def main(drafts):
    read = s["verified"]
    sha = lib["sha"]
    d = read(drafts / "drafts.json")
    w = drafts.parent
    verified = runpy.run_path(str(Path(__file__).with_name("replay-shot-choice.py")))["verified"]
    guard = verified("s01-guard")
    pool = verified("s01-pool")
    assert d["pool"] == sha(w / "s01-pool.json") and pool["input"] == sha(w / "s01-guard.json")
    results = []
    for game, plan in d["games"].items():
        for i, row in enumerate(plan["lines"]):
            requests = claims(row["text"])
            if not requests:
                continue
            candidates = {}
            for mode in ("hybrid", "semantic"):
                (r,) = [
                    x
                    for x in guard["rows"]
                    if x["game"] == game
                    and x["kind"] == "draft"
                    and x["mode"] == mode
                    and x["query"] == row["text"]
                ]
                for hit in pool["results"][game + "-" + mode]["pool"][i]:
                    c = r["checks"][hit["rank"] - 1]
                    assert (
                        c["source"] == hit["clip"]["sourceSha256"]
                        and c["start"] <= hit["frame"] < c["end"]
                    )
                    key = hit["event"]
                    if key in candidates:
                        assert candidates[key]["facts"] == c["facts"]
                        continue
                    candidates[key] = dict(
                        event=key,
                        frame=hit["frame"],
                        facts=c["facts"],
                        checks=[audit(q, c["facts"]) for q in requests],
                    )
            chosen = row["B"]["pick"]
            if chosen:
                assert candidates[chosen["event"]]["facts"] == chosen["facts"]
            print(
                game,
                i + 1,
                [q["mention"] for q in requests],
                len(candidates),
                Counter(a["level"] for e in candidates.values() for a in e["checks"]),
                [a["level"] for a in candidates[chosen["event"]]["checks"]] if chosen else "-",
            )
            results.append(
                dict(
                    game=game,
                    line=i + 1,
                    text=row["text"],
                    offset=row["offset"],
                    frames=row["frames"],
                    claims=requests,
                    chosen=chosen and chosen["event"],
                    candidates=list(candidates.values()),
                )
            )
    out = Path(mkdtemp(dir=drafts, prefix="quantity-"))
    print(out)
    lib["save"](
        out / "review.json", dict(schemaVersion=1, drafts=sha(drafts / "drafts.json"), rows=results)
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
