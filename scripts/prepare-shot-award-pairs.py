"""Pair real pickup receipts with matching and conflicting requests. Text support only."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("probe-shot-award.py")))
read, sha = s["read"], s["sha"]


def main(root, loc):
    path = root / "sentences.json"
    d = read(path)
    original = loc / "readback-gqvzrm03" / "readback.json"
    r = read(original)
    moments = read(loc / "locations.json")
    assert (
        r["locations"] == sha(loc / "locations.json") and r["inputs"]["source"] == moments["source"]
    )
    frames = [dict(us=moments["rows"][x["index"]]["us"], **x) for x in r["rows"]]
    rows = []
    for x in d["rows"]:
        if x.get("key") != "A" or "hits" not in x or not any(h["clear"] for h in x["hits"]):
            continue
        source, a, b = x["event"]
        assert source == moments["source"]
        window = [t for t in frames if a <= t["us"] < b]
        name = [t["us"] for t in window if t["name"]]
        count = [
            (t["us"], t["left"], t["right"])
            for t in window
            if t["left"] and t["right"] and int(t["right"]) == int(t["left"]) + 1
        ]
        pairs = [
            (u, v, left, right) for u in name for v, left, right in count if 0 < v - u <= 1500000
        ]
        print(a, name, count, len(pairs))
        if not pairs:
            continue
        u, v, left, right = pairs[0]
        text = f"物品提示“奇想星”，随后计数从{left}变成{right}。"
        for kind, claim in [
            ("match", f"获得奇想星，计数从{left}变成{right}"),
            ("reverse", f"奇想星计数从{right}变成{left}"),
            ("different", f"获得装扮比拼分数，分数从{left}变成{right}"),
            ("cause", f"按评级获得奇想星，计数从{left}变成{right}"),
        ]:
            rows.append(
                dict(
                    key=kind,
                    positive=kind == "match",
                    obs=text,
                    claim=claim,
                    event=x["event"],
                    evidence=[u, v],
                )
            )
    out = Path(mkdtemp(dir=root, prefix="relation-pairs-"))
    print(out, len(rows))
    s["save"](
        out / "sentences.json",
        dict(
            schemaVersion=1,
            input=sha(path),
            readback=sha(original),
            rows=rows,
            texts=["要求 " + x["claim"] + "。镜头记录 " + x["obs"] for x in rows],
        ),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
