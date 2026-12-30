"""Compare action text on the chosen event, witnessed events and intersecting events."""

import json
import re
import runpy
import sqlite3
import sys
from collections import Counter
from contextlib import closing
from pathlib import Path

from gamingcreator.application.retrieval import _positive_actions, _query_actions


def script(name):
    return runpy.run_path(str(Path(__file__).with_name(name + ".py")))


lib = script("probe-shot-library")
verified = script("review-shot-drafts")["verified"]
studio = script("replay-shot-choice")
flag = script("compare-shot-negation")["Scoped"]("local")


def check(text, facts):
    required = _query_actions(text)
    if not required or flag.search(text):
        return "skip"
    clauses = [
        a
        for f in facts
        for a in re.split("[，。；！]", f)
        if not re.search("没有|未见|未发生|未出现|未观察|无法|并未|未能|未显示|不含|看不清", a)
    ]
    present = _positive_actions("。".join(clauses))
    if not required & present:
        return "hold"
    return "partial" if required - present else "matched"


def scan(root, c, frames):
    with closing(
        sqlite3.connect("file:" + (root / "timeline.sqlite3").as_posix() + "?mode=ro", uri=True)
    ) as db:
        rows = db.execute(
            """SELECT start_us,end_us,observable_facts_json,event_id FROM semantic_events
    WHERE run_id=? AND media_id=? AND start_us<? AND end_us>? ORDER BY start_us,event_id""",
            (c["runId"], c["sourceSha256"], c["endUs"], c["startUs"]),
        ).fetchall()
    return [
        dict(
            start=a, end=b, facts=json.loads(raw), event=e, witness=any(a <= t < b for t in frames)
        )
        for a, b, raw, e in rows
    ]


def evaluate(q, events):
    return {
        k: check(q, [f for row in events if k == "overlap" or row["witness"] for f in row["facts"]])
        for k in ("overlap", "witness")
    }


def main(scope, drafts):
    old = script("compare-shot-choice")["legacy"]()
    study = verified(drafts / "drafts.json")
    verdicts = []
    for x in old:
        root = Path(
            json.loads((studio["OBS"] / f"{x['game']}-vectors.json").read_bytes())["project"]
        )
        events = scan(root, x["clip"], [f[0] for f in x["frames"]])
        status = evaluate(x["text"], events)
        votes = set(x["votes"].values())
        verdicts.append(
            dict(
                id=x["id"],
                text=x["text"],
                clip=x["clip"],
                events=events,
                vote=next(iter(votes)) if len(votes) == 1 else "分歧",
                **status,
            )
        )
    current = []
    for game, d in study["games"].items():
        for i, r in enumerate(d["lines"], 1):
            h = r["B"]["pick"]
            if not h:
                continue
            events = scan(Path(studio["PROJECTS"][game]), h["clip"], [h["frame"]])
            (chosen,) = [e for e in events if e["event"] == h["event"]]
            assert chosen["witness"] and chosen["facts"] == h["facts"]
            current.append(
                dict(
                    game=game,
                    line=i,
                    event=h["event"],
                    chosen=check(r["text"], h["facts"]),
                    **evaluate(r["text"], events),
                )
            )
    for key in ("overlap", "witness"):
        print(key, Counter((r[key], r["vote"]) for r in verdicts if r[key] != "skip"))
    for key in ("chosen", "overlap", "witness"):
        print(
            key,
            Counter(r[key] for r in current),
            [(r["game"], r["line"]) for r in current if r[key] == "hold"],
        )
    lib["save"](
        scope / "actions.json",
        dict(
            schemaVersion=1,
            drafts=lib["sha"](drafts / "drafts.json"),
            legacy=verdicts,
            lines=current,
        ),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
