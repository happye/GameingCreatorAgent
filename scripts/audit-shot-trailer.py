"""Read-only audit of archived trailer windows, including failed-run evidence. Never selects clips."""

import asyncio
import json
import runpy
import sqlite3
import sys
from contextlib import closing
from html import escape
from pathlib import Path
from tempfile import mkdtemp

from gamingcreator.ui.analysis_gap_repair import SqliteTimelineStore, get_repair_state


async def state(root):
    project = root.parents[1].resolve()
    store = await SqliteTimelineStore.open(project, read_only=True)
    try:
        return await get_repair_state(store, project, root.name)
    finally:
        await store.close()


s = runpy.run_path(str(Path(__file__).with_name("compare-shot-action-evidence.py")))
lib = s["lib"]


def db(root):
    return sqlite3.connect(
        (root.parents[1] / "timeline.sqlite3").resolve().as_uri() + "?mode=ro", uri=True
    )


def observations(root, plan):
    p = root / "media/media-manifest.json"
    manifest = json.loads(p.read_bytes())
    src = Path(manifest["media"]["sourcePath"])
    assert lib["sha"](src) == manifest["media"]["sha256"] == plan["sourceSha256"]
    images = {r["evidenceId"]: r for r in manifest["images"]}
    coverage = json.loads((root / "analysis_coverage.json").read_bytes())
    stages = {
        w["stageId"]
        for w in coverage["windows"]
        if w["status"] == "completed" and w["invocationVerified"]
    }
    assert {w["stageId"] for w in coverage["windows"]} - stages == {
        t["stageId"] for t in plan["targets"]
    }
    events = []
    with closing(db(root)) as c:
        record = c.execute(
            "select manifest_hash,config_hash,pipeline_hash from analysis_runs where run_id=? and status='failed' and error_code='analysis.coverage_gap'",
            (root.name,),
        ).fetchone()
        assert record == (lib["sha"](p), coverage["configHash"], coverage["pipelineHash"])
        assert (
            coverage["runId"] == plan["runId"] == root.name
            and coverage["sourceSha256"] == plan["sourceSha256"]
        )
        for eid, stage, a, b, f, t in c.execute(
            """select event_id,stage_id,start_us,end_us,observable_facts_json,mechanic_tags_json from semantic_events where run_id=? and media_id=? order by start_us,event_id""",
            (root.name, plan["sourceSha256"]),
        ):
            if stage not in stages:
                continue
            frames = []
            for key, digest, at in c.execute(
                """select evidence_id,content_hash,start_us from evidence join event_evidence using(run_id,evidence_id,media_id) where run_id=? and event_id=? and kind='image' order by start_us""",
                (root.name, eid),
            ):
                im = images[key]
                assert im["sourceUs"] == at and im["sha256"] == digest == lib["sha"](
                    p.parent / im["path"]
                )
                frames.append(im)
            assert frames
            events.append(
                dict(
                    id=eid,
                    stage=stage,
                    start=a,
                    end=b,
                    facts=json.loads(f),
                    tags=json.loads(t),
                    frames=frames,
                )
            )
    return src, events, len(stages)


def intersects(x, lo, hi):
    return x["start"] < hi and x["end"] > lo


def main(scope):
    gaps = s["verified"](scope / "gaps.json")
    old, root = [Path(r["project"]) / "runs" / r["run"] for r in gaps["runs"]]
    plan = asyncio.run(state(root))
    assert plan["status"] == "ready" and all(
        x["source"] == plan["sourceSha256"] for x in gaps["runs"]
    )
    src, events, n = observations(root, plan)
    with closing(db(old)) as c:
        last = c.execute(
            "select max(end_us) from semantic_events where run_id=? and media_id=?",
            (old.name, plan["sourceSha256"]),
        ).fetchone()[0]
    assert last < min(x["startUs"] for x in plan["targets"])
    out = Path(mkdtemp(dir=scope, prefix="trailer-"))
    print(out, n, len(events), last)
    page = [
        """<!doctype html><html lang=zh-CN><meta charset=utf-8><title>暖暖 · 缺镜核查</title>
 <style>body{max-width:1040px;margin:auto;padding:2%;font:17px/1.7 system-ui;color:#202942;background:#f1f5f9}article{background:white;border-radius:16px;padding:16px;margin:18px 0}img{width:24%;margin:2px}summary,a{cursor:pointer;color:#13588a}b{color:#943525}</style>
 <h1>宣传片里能看到什么</h1><b>仅供复核。分析未完成，所有片段均不进入选镜。</b>
 <p>展开下方记录，先看图片，再核对模型当时的描述。动作词相同也可能指不同的对象。时间沿用原片时钟。</p>"""
    ]

    def card(e):
        pics = []
        for frame in e["frames"]:
            url = (root / "media" / frame["path"]).resolve().as_uri()
            pics.append(
                f'<a href="{url}"><img src="{url}" alt="{frame["sourceUs"] / 1e6:.3f} 秒"></a>'
            )
        text = escape(" ".join(e["facts"]))
        return f"<details><summary>{e['start'] / 1e6:.3f}–{e['end'] / 1e6:.3f} 秒 · {escape('、'.join(e['tags']))}</summary>{''.join(pics)}<p>旧模型描述 · {text}</p></details>"

    traces = []
    for row in gaps["lines"]:
        if row["game"] != "nikki":
            continue
        lo, hi = row["start"] * 1000000, row["end"] * 1000000
        hits = [e for e in events if intersects(e, lo, hi)]
        assert not any(x["startUs"] < hi and x["endUs"] > lo for x in plan["targets"])
        status = s["check"](row["text"], [f for e in hits for f in e["facts"]])
        traces.append(dict(line=row["line"], check=status, events=[x["id"] for x in hits]))
        print(row["line"], len(hits), status)
        page.append(
            f'<article><h2>第 {row["line"]} 句 · {escape(row["text"])}</h2><a href="{src.resolve().as_uri()}#t={row["start"]},{row["end"]}">回看原片 {row["start"]}–{row["end"]} 秒</a><p>{escape(row["note"])}</p>{"".join(map(card, hits))}</article>'
        )
    for word, note in [
        ("子弹", "靶心出现火花，无法由此判断敌方子弹被消除。"),
        ("恢复", "这里的恢复指恢复站立姿态，未提到血量。"),
    ]:
        matches = [x for x in events if any(word in f for f in x["facts"])]
        print(word, len(matches))
        page.append(
            f"<article><h2>全文检索「{word}」 · {len(matches)} 条</h2>{note}{''.join(map(card, matches))}</article>"
        )
    lib["save"](
        out / "review.json",
        dict(
            schemaVersion=1,
            gaps=lib["sha"](scope / "gaps.json"),
            coverage=lib["sha"](root / "analysis_coverage.json"),
            source=plan["sourceSha256"],
            run=root.name,
            targets=plan["targets"],
            maxCostCny=plan["maxCostCny"],
            oldEndUs=last,
            completed=n,
            events=events,
            traces=traces,
        ),
    )
    (out / "index.html").write_text("".join(page), encoding="utf8")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
