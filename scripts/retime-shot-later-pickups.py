"""Apply the same one-second window rule to the remaining occurrences, including reused controls."""

import asyncio
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

r = runpy.run_path(str(Path(__file__).with_name("retime-shot-award.py")))
review = runpy.run_path(str(Path(__file__).with_name("review-shot-award-studio.py")))
read, sha = r["read"], r["sha"]


async def main(root, old, new):
    data = read(root / "later.json")
    original = read(root.parent / "cuts.json")
    assert data["input"] == sha(root.parent / "cuts.json")
    assert data["readback"] == sha(old / "readback.json")
    assert original["input"] == sha(root.parents[1] / "study.json")
    source = read(root.parents[1] / "study.json")["source"]
    expected = {x["eventId"]: x["observableFacts"][0] for x in source["view"]["timeline"]}
    first, second = [read(d / "readback.json") for d in (old, new)]
    assert first["locations"] == second["locations"] == sha(new.parent / "locations.json")
    groups = {}
    for key, m in data["cuts"].items():
        stem = key.rsplit("-", 1)[0]
        if data["cuts"][stem + "-60"]["reused"]:
            continue
        path = root.parent if m["reused"] else root
        report = first if m["reused"] else second
        assert report["inputs"][key] == sha(path / (key + ".mp4")) == m["sha"]
        groups[key] = review["observation"](key, m, report, expected[stem])
        print(key, r["support"](groups[key], 0, m["frames"]))
    out = Path(mkdtemp(dir=root, prefix="extension-"))
    summary = dict(
        schemaVersion=1,
        source=sha(root / "later.json"),
        output=sha(new / "readback.json"),
        groups=groups,
    )
    r["r"]["lib"]["save"](out / "summary.json", summary)
    await r["balance"](out, new.parent, summary)


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
