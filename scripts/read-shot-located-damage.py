"""V03. Read damage relative to located label, with no target-frame absolute coordinates."""

import asyncio
import runpy
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp

m = runpy.run_path(str(Path(__file__).with_name("extend-shot-burst.py")))
s, b = m["s"], m["b"]
d = b["d"]


async def run(root):
    found = s["read"](root / "search.json")
    folder = root.parents[3]
    assert found["source"] == b["KEY"] and found["parent"] == s["sha"](root.parent / "bind.json")
    loc = {int(i): x for i, x in found["records"].items()}
    src = s["read"](folder / (b["KEY"] + ".json"))
    assert set(loc) == set(range(len(src["times"]))) - set(range(302, 327))
    assert all(x["us"] == src["times"][i] for i, x in loc.items())
    out = Path(mkdtemp(dir=root, prefix="numbers-"))
    print(out, flush=True)
    rows = {}
    paths = []
    info = []
    for i, im in s["frames"](
        folder, b["KEY"], [i for i, x in loc.items() if x["score"] >= 0.5], 1920, 1080, None
    ):
        x, y = loc[i]["x"], loc[i]["y"]
        crop = im[y - 2 : y + 34, x + 167 : x + 261]
        if crop.shape != (36, 94, 3):
            print("offscreen", i)
            continue
        row = rows[i] = dict(data={})
        p = out / f"roi-{i}.png"
        s["write"](p, im[y - 2 : y + 34, x : x + 261])
        row["sha"] = s["sha"](p)
        for mode, img in d["number_views"](crop):
            if mode == "native":
                continue
            path = out / f"{mode}-{i}.png"
            s["write"](path, img)
            paths.append(path)
            info.append((i, mode))
    res = await d["WindowsOcrEngine"](out).recognize(
        paths, ("en-US",), d["CancellationContext"]("numbers", 300)
    )
    assert not res.failed and len(res.readings) == len(paths)
    for item in res.readings:
        i, mode = info[item.index]
        txt = "".join(x["text"] for x in asdict(item)["lines"]).replace(" ", "")
        rows[i]["data"][mode] = dict(text=txt, sha=s["sha"](paths[item.index]))
    for x in rows.values():
        x["value"] = m["parse"](x, 2)
    # Only use labels for scoring below this point.
    data = s["read"](root.parent / "bind.json")
    refs = {int(i): v for g in data["references"].values() for i, v in g.items() if int(i) > 326}
    base = set(src["base"])
    for threshold in [0.5, 0.6]:
        anchors = [x["us"] for x in loc.values() if x["us"] in base and x["score"] >= threshold]
        for radius in [0, 500000, None]:
            plan = {
                i: x["value"]
                for i, x in rows.items()
                if loc[i]["score"] >= threshold
                and (radius is None or any(abs(loc[i]["us"] - t) <= radius for t in anchors))
            }
            good = [i for i, x in plan.items() if x is not None and refs.get(i) == x]
            print(
                threshold,
                radius,
                len(anchors),
                len(plan),
                len(good),
                len({refs[i] for i in good}),
                [(i, x) for i, x in plan.items() if x is not None and refs.get(i) != x],
            )
    print("empty", [(i, x["value"]) for i, x in rows.items() if i in data["absent"]])
    s["s"]["lib"]["save"](
        out / "numbers.json",
        dict(schemaVersion=1, parent=s["sha"](root / "search.json"), records=rows),
    )


if __name__ == "__main__":
    asyncio.run(run(Path(sys.argv[1])))
