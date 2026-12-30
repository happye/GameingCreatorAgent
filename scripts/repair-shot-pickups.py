"""S02. Compare one change of source bounds and an optional non-repeated pickup."""

import asyncio
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

tools = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))
lib = tools["lib"]
sha = lib["sha"]
verified = tools["verified"]
sync = tools["hud"]["script"]("align-shot-words")


def bursts(rows, times):
    found = []
    for r in rows:
        if r["score"] < 0.9:
            continue
        i = r["index"]
        if (
            not found
            or i != found[-1][-1]["index"] + 1
            or r["line"] != found[-1][-1]["line"]
            or r["video"] != found[-1][-1]["video"]
        ):
            found.append([])
        found[-1].append(r)
    events = []
    for group in found:
        names = [r["index"] for r in group if r["name"]]
        pairs = [(r["index"], r["left"], r["right"]) for r in group if r["left"] and r["right"]]
        if not names or not pairs or len(set(p[1:] for p in pairs)) != 1:
            continue
        i, a, b = pairs[0]
        if int(b) != int(a) + 1 or not 0 < times[i]["us"] - times[max(names)]["us"] <= 1500000:
            continue
        events.append(
            dict(
                start=times[names[0]]["us"],
                end=times[pairs[-1][0]]["us"],
                first=names[0],
                last=pairs[-1][0],
                left=a,
                right=b,
                line=group[0]["line"],
                video=group[0]["video"],
            )
        )
    return events


def adjust(start, n, event, limit, pad=200000):
    length = (n * 1000000 + 29) // 30
    lo = max(0, event["end"] + pad - length)
    hi = min(limit - length, event["start"] - pad)
    if lo > hi:
        return None
    return min(hi, max(lo, start))


def nearest(clip, events):
    matches = [e for e in events if clip["startUs"] <= e["end"] and e["start"] < clip["endUs"]]
    if len(matches) != 1:
        raise ValueError("ambiguous or empty pickup")
    return matches[0]


async def main(loc, source, draft):
    source_data = verified(source / "readback.json")
    d = verified(loc / "locations.json")
    assert source_data["locations"] == sha(loc / "locations.json") and source_data["inputs"] == {
        "source": d["source"]
    }
    events = bursts(source_data["rows"], d["rows"])
    print([(e["first"], e["last"]) for e in events])
    folder = Path(mkdtemp(dir=loc, prefix="repair-"))
    print(folder, flush=True)
    mf, m = tools["hud"]["evidence"](loc.parent)
    media = m["media"]
    assert sha(Path(media["sourcePath"])) == d["source"]
    i, x, y = d["seed"]
    patch = tools["hud"]["template"](tools["hud"]["gray"](mf.parent / m["images"][i]["path"]), x, y)
    g = verified(draft / "drafts.json")["games"]["nikki"]
    assert sha(Path(g["wav"])) == g["voiceSha"]
    raw = tools["inputs"](draft)
    plans = {}
    reserved = set()
    for key, line, version in [
        ("history", 31, "history31"),
        ("draft", 16, "draft16"),
        ("draft", 31, "draft31"),
    ]:
        row = raw[key][1][line - 1]
        c = row["clip"]
        assert c["sourceSha256"] == d["source"]
        event = nearest(c, events)
        n = row["frames"]
        moved = adjust(c["startUs"], n, event, media["durationUs"])
        if moved is None:
            raise ValueError("too short")
        plans[version] = dict(line=line, before=c["startUs"], start=moved, count=n, event=event)
        if key == "draft" and event["first"] in reserved:
            # Only use candidates already approved for this row's study pool, never a failed source.
            relations = verified(loc.parent.parent / "relations.json")
            (query,) = [q for q in relations["rows"] if q["game"] == "nikki" and q["line"] == line]
            assert query["text"] == g["lines"][line - 1]["text"]
            for opt in query["options"]:
                if opt["clip"]["sourceSha256"] != d["source"] or any(
                    check["missing"]["fact"] for check in opt["checks"]
                ):
                    continue
                alternatives = [
                    e
                    for e in events
                    if e["first"] not in reserved and e["start"] <= opt["frame"] <= e["end"]
                ]
                if len(alternatives) != 1:
                    continue
                alt = alternatives[0]
                start = adjust(opt["clip"]["startUs"], n, alt, media["durationUs"])
                if start is not None:
                    plans[version + "alt"] = dict(
                        line=line,
                        before=c["startUs"],
                        start=start,
                        count=n,
                        event=alt,
                        choice=opt["event"],
                        rank=opt["rank"],
                    )
                    break
        if key == "draft":
            reserved.add(event["first"])
    inputs = {}
    for key, p in plans.items():
        r = g["lines"][p["line"] - 1]
        # Hold audio on exact frame boundaries, to avoid shifting the voice with the source.
        v = dict(
            job=Path(g["wav"]).parents[1].name,
            start=r["offset"] * 735,
            end=(r["offset"] + r["frames"]) * 735,
        )
        for name, start in [(key, p["start"])] + (
            [] if "choice" in p else [(key + "base", p["before"])]
        ):
            layout = [dict(run="src", start=start / 1e6, count=p["count"])]
            export = await sync["render_layout"](folder, {"src": media}, v, name, layout)
            clip = dict(
                startUs=start,
                endUs=start + (p["count"] * 1000000 + 29) // 30,
                sourceSha256=d["source"],
            )
            lines = [dict(line=p["line"], offset=0, frames=p["count"], clip=clip)]
            inputs[name] = (
                folder / export["name"],
                tools["mapping"](lines, d["source"], d["rows"]),
            )
            print(name, start, flush=True)
    out = await tools["measure"](loc, patch, inputs)
    evidence = verified(out / "readback.json")
    result = bursts(evidence["rows"], d["rows"])
    print("paired", [(e["video"], e["first"], e["last"]) for e in result])
    lib["save"](
        folder / "repairs.json",
        dict(
            schemaVersion=1,
            source=sha(source / "readback.json"),
            drafts=sha(draft / "drafts.json"),
            events=events,
            plans=plans,
            readback=out.name,
            receipt=sha(out / "readback.json"),
            paired=result,
        ),
    )


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
