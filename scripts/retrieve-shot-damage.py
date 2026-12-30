"""S01 offline. Search actual timestamped OCR observations against controlled requests."""

import asyncio
import re
import runpy
import sys
import unicodedata
from decimal import Decimal
from fractions import Fraction
from pathlib import Path
from tempfile import mkdtemp

from gamingcreator.application.inputs import AnalysisConfig
from gamingcreator.application.retrieval import search_timeline
from gamingcreator.application.storage import RunConfiguration, RunStatus, StoredRun, StoredTimeline
from gamingcreator.domain.models import EvidenceReference, SemanticEvent
from gamingcreator.domain.time import SourceInstant, SourceRange

m = runpy.run_path(str(Path(__file__).with_name("read-shot-located-damage.py")))
s = m["s"]


async def timeline(root, src, rows):
    identity = src["identity"]
    duration = identity["duration"]
    path = Path(src["path"])
    key = identity["source"]
    from gamingcreator.application.providers import CancellationContext
    from gamingcreator.infrastructure.ffmpeg_media import FfmpegMediaProcessor

    asset = await FfmpegMediaProcessor(Path.cwd()).probe(
        path, CancellationContext("number-probe", 300)
    )
    assert (
        asset.sha256 == key
        and asset.origin_seconds == Fraction(identity["origin"])
        and asset.duration_us == duration
    )
    config = RunConfiguration(
        AnalysisConfig("offline", "windows-ocr", 10, 10), Decimal("1"), "offline", key
    )
    run = StoredRun(
        "study", asset, config, s["sha"](root / "numbers.json"), RunStatus.COMPLETED, None
    )
    evidence = []
    events = []
    for i, x in sorted(rows.items()):
        p = root / f"roi-{i}.png"
        assert s["sha"](p) == x["sha"]
        t = src["times"][i]
        frame = f"study:image:{i}"
        evidence.append(
            EvidenceReference(
                frame,
                asset.media_id,
                "image",
                SourceInstant(t, duration),
                p,
                x["sha"],
                "windows-ocr",
            )
        )
        events.append(
            SemanticEvent(
                f"n{i}",
                asset.media_id,
                "study",
                SourceRange(t, src["times"][i + 1], duration),
                (f"累计伤害 DAMAGE {x['value']}",),
                ("战斗",),
                (frame,),
                "visual",
                None,
            )
        )
    return StoredTimeline(run, (), tuple(evidence), (), tuple(events), ())


def request(text):
    x = unicodedata.normalize("NFKC", text).strip()
    match = re.fullmatch(
        r"(?:累计伤害|总伤害|DAMAGE)(?:栏)?(?:显示|为|是|达到)?\s*([1-9][0-9]{2,3}|[1-9],[0-9]{3})(?:点)?[。！]?",
        x,
        re.I,
    )
    return int(match[1].replace(",", "")) if match else None


def questions(v):
    return [
        ("exact", f"累计伤害达到{v}点"),
        ("grouped", f"总伤害为{v:,}"),
        ("sameComma", f"累计伤害达到{v:,}点"),
        ("alias", f"总伤害为{v}"),
        ("fullwidth", f"累计伤害达到{v:,}点".replace(",", "，")),
        ("english", f"DAMAGE栏显示{v}"),
        ("combo", f"{v}连击"),
        ("critical", f"单次暴击伤害{v}点"),
        ("denial", f"累计伤害不是{v}点"),
        ("bound", f"累计伤害超过{v}点"),
    ]


async def run(root):
    data = s["read"](root / "numbers.json")
    loc = s["read"](root.parent / "search.json")
    assert data["parent"] == s["sha"](root.parent / "search.json")
    src = s["read"](root.parent.parents[3] / (loc["source"] + ".json"))
    rows = {int(i): x for i, x in data["records"].items() if x["value"] is not None}
    t = await timeline(root, src, rows)
    ref = s["read"](root.parents[1] / "bind.json")
    assert loc["parent"] == s["sha"](root.parents[1] / "bind.json")
    labels = {int(i): v for g in ref["references"].values() for i, v in g.items() if int(i) > 326}
    available = {x["value"] for x in rows.values()}
    out = Path(mkdtemp(dir=root, prefix="queries-"))
    results = []
    for v in sorted(set(labels.values())):
        for kind, q in questions(v):
            hits = await search_timeline(t, q, mode="lexical")
            ids = [int(x.event_id[1:]) for x in hits.candidates]
            target = request(q)
            normalized = (
                await search_timeline(
                    t, re.sub(r"(?<=[0-9])[,，](?=[0-9]{3}(?![0-9]))", "", q), mode="lexical"
                )
                if target is not None and ("," in q or "，" in q)
                else hits
            )
            clean = [int(x.event_id[1:]) for x in normalized.candidates]
            filtered = [i for i in ids if rows[i]["value"] == target]
            direct = [i for i, x in rows.items() if x["value"] == target]
            expected = (
                v
                if kind in ("exact", "grouped", "english", "sameComma", "alias", "fullwidth")
                and v in available
                else None
            )
            results.append(
                dict(
                    kind=kind,
                    q=q,
                    want=expected,
                    top=ids,
                    clean=clean,
                    bound=filtered,
                    index=sorted(direct),
                )
            )
    for k, _ in questions(1000):
        for present in [True, False]:
            group = [r for r in results if r["kind"] == k and (r["want"] is not None) == present]
            if not group:
                continue
            print(
                k,
                present,
                len(group),
                *[
                    sum(
                        bool(r[a]) and (not present or labels.get(r[a][0]) == r["want"])
                        for r in group
                    )
                    for a in ("top", "clean", "bound", "index")
                ],
            )
    s["s"]["lib"]["save"](
        out / "queries.json",
        dict(schemaVersion=1, parent=s["sha"](root / "numbers.json"), rows=results),
    )
    print(out)


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1])))
