"""Render the two selected S02 changes together at the original B diagnostic resolution."""

import asyncio
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

t = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))
lib = t["lib"]
sha = lib["sha"]
verified = t["verified"]
renderer = t["hud"]["script"]("render-shot-drafts")
allocation = t["hud"]["script"]("compare-shot-allocation")


async def main(rep, draft):
    loc = rep.parent
    z = verified(rep / "repairs.json")
    assert z["drafts"] == sha(draft / "drafts.json")
    data = verified(draft / "drafts.json")["games"]["nikki"]
    d = verified(loc / "locations.json")
    source = d["source"]
    mf, m = t["hud"]["evidence"](loc.parent)
    i, x, y = d["seed"]
    patch = t["hud"]["template"](t["hud"]["gray"](mf.parent / m["images"][i]["path"]), x, y)
    clips = [row["B"]["pick"] for row in data["lines"]]
    before = allocation["summarize"](clips)
    changes = []
    maps = []
    relations = verified(loc.parent.parent / "relations.json")
    for key in ("draft16", "draft31alt"):
        p = z["plans"][key]
        line = p["line"]
        hit = clips[line - 1]
        c = hit["clip"]
        assert c["startUs"] == p["before"] and c["sourceSha256"] == source
        if "choice" in p:
            (item,) = [
                o
                for r in relations["rows"]
                if r["game"] == "nikki" and r["line"] == line
                for o in r["options"]
                if o["event"] == p["choice"]
            ]
            assert item["clip"]["runId"] == c["runId"] and item["clip"]["sourceSha256"] == source
            hit.update(event=item["event"], rank=item["rank"], frame=item["frame"])
        c.update(startUs=p["start"], endUs=p["start"] + (p["count"] * 1000000 + 29) // 30)
        assert c["startUs"] <= hit["frame"] < c["endUs"]
        row = data["lines"][line - 1]
        maps.append(dict(line=line, offset=row["offset"], frames=row["frames"], clip=c))
        changes.append(
            dict(line=line, clip=c, event=hit["event"], anchor=hit["frame"], rank=hit["rank"])
        )
    out = Path(mkdtemp(dir=rep, prefix="merged-"))
    # Only the render inputs travel to the edit. Earlier reasoning stays with the original.
    for row in data["lines"]:
        h = row["B"]["pick"]
        row["B"] = dict(pick=dict(clip=h["clip"]) if h else None)
        row.pop("C", None)
        row.pop("A", None)
    lib["save"](
        out / "drafts.json",
        dict(schemaVersion=1, games=dict(nikki=data), previous=z["drafts"], changes=changes),
    )
    print(out, flush=True)
    result = await renderer["render"](out, "nikki", data)
    result.update(
        changes=changes,
        before=before,
        after=allocation["summarize"](clips),
        original=z["drafts"],
        repairs=sha(rep / "repairs.json"),
    )
    lib["save"](out / "merged.json", result)
    print(result["frames"], min(result["correlation"]), before, result["after"], flush=True)
    paths = {"merged": (out / "nikki.mp4", t["mapping"](maps, source, d["rows"]))}
    rb = await t["measure"](loc, patch, paths)
    lib["save"](
        out / "checked.json",
        dict(
            schemaVersion=1,
            folder=rb.name,
            sha=sha(rb / "readback.json"),
            input=sha(out / "merged.json"),
        ),
    )


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
