"""T03. Re-read the original HUD through the encoded inset versions, confirm two views agree."""

import asyncio
import runpy
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp

e = runpy.run_path(str(Path(__file__).with_name("export-shot-damage.py")))
s, d = e["s"], e["d"]


async def run(root, reference):
    info = s["read"](root.parent / "search.json")
    src = s["read"](root.parent.parents[3] / (info["source"] + ".json"))
    points = [x for x in info["records"].values() if x["score"] >= 0.6 and x["us"] in src["base"]]
    pos = tuple(int(e["median"](x[k] for x in points)) for k in ("x", "y"))
    labels = {
        int(i): v
        for g in s["read"](reference / "bind.json")["references"].values()
        for i, v in g.items()
        if int(i) > 326
    }
    out = Path(mkdtemp(dir=root, prefix="two-"))
    print(out, flush=True)
    for scale in (1, 2):
        p = root / f"scale-{scale}.json"
        data = s["read"](p)
        assert (
            s["sha"](root / data["file"]) == data["sha"]
            and s["sha"](reference / "bind.json") == data["reference"]
        )
        subset = out / str(scale)
        subset.mkdir()
        paths, meta = e["extract"](root / data["file"], pos, 0, subset)
        result = await d["WindowsOcrEngine"](subset).recognize(
            paths, ("en-US",), d["CancellationContext"]("pair", 300)
        )
        assert not result.failed and len(result.readings) == len(paths)
        rows = {i: dict(data={}, panel=data["rows"][str(i)]["value"]) for i in e["IDS"]}
        for v in result.readings:
            i, k = meta[v.index]
            rows[i]["data"][k] = dict(
                text="".join(x["text"] for x in asdict(v)["lines"]).replace(" ", ""),
                sha=s["sha"](paths[v.index]),
            )
        for x in rows.values():
            x["plain"] = e["m"]["m"]["parse"](x, 2)
            x["either"] = e["m"]["b"]["choose"]([x["plain"], x["panel"]])
            x["both"] = x["plain"] if x["plain"] == x["panel"] else None
        for mode in ("plain", "panel", "either", "both"):
            good = [i for i, x in rows.items() if x[mode] is not None and x[mode] == labels.get(i)]
            print(
                scale,
                mode,
                len(good),
                len({labels[i] for i in good}),
                [
                    (i, x[mode])
                    for i, x in rows.items()
                    if x[mode] is not None and x[mode] != labels.get(i)
                ],
                flush=True,
            )
        s["s"]["lib"]["save"](
            out / f"pair-{scale}.json", dict(schemaVersion=1, parent=s["sha"](p), rows=rows)
        )


if __name__ == "__main__":
    asyncio.run(run(*map(Path, sys.argv[1:])))
