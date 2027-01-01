"""Check whether the ordinary inventory command finds the known shared footage from the S01 pool."""

import runpy
import subprocess
import sys
from pathlib import Path
from tempfile import mkdtemp

from gamingcreator.application.benchmark_plan_draft import inventory_to_draft
from gamingcreator.application.benchmark_review import decode_object

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read, sha = s["read"], s["sha"]


def main(screen, transfer):
    expected = read(screen / "screen.json")
    drafts = read(screen.parent / "drafts.json")["games"]
    files = {
        d["sha256"]: Path(d["sourcePath"]) for g in drafts.values() for d in g["sources"].values()
    }
    records = read(transfer / "sources.json")["records"]
    for key in set(expected["times"]) - files.keys():
        p = transfer / (key + ".json")
        assert sha(p) == records[key]
        files[key] = Path(read(p)["path"])
    assert files.keys() == expected["times"].keys()
    out = Path(mkdtemp(dir=screen, prefix="inventory-"))
    print(out, flush=True)
    command = [
        sys.executable,
        "-B",
        "-m",
        "gamingcreator",
        "inventory-sources",
        "--input",
        *map(str, files.values()),
        "--output",
        str(out / "inventory.json"),
    ]
    subprocess.run(command, check=True)
    check(screen, out)


def check(screen, out):
    expected = read(screen / "screen.json")
    report = decode_object((out / "inventory.json").read_bytes())
    draft, notes = inventory_to_draft((out / "inventory.json").read_bytes())
    hashes = {r["sourceId"]: r["sha256"] for r in report["sources"]}
    assert set(expected["times"]) == set(hashes.values()) and not report["failedSources"]
    assert all(row["recordingGroup"] is None for row in draft["sources"])
    results = []
    for item in report["sharedFootageCandidates"]:
        a, b = hashes[item["sourceA"]], hashes[item["sourceB"]]
        (pair,) = [p for p in expected["pairs"] if {p["a"], p["b"]} == {a, b}]
        fast = pair["hits"][0] if pair["hits"] else None
        results.append(
            dict(
                a=a,
                b=b,
                offset=item["offsetSeconds"],
                sampled=fast,
                votes=item["matchedVotes"],
                total=item["comparedVotes"],
            )
        )
    print(results)
    s["lib"]["save"](
        out / "comparison.json",
        dict(
            schemaVersion=1,
            input=sha(screen / "screen.json"),
            inventory=sha(out / "inventory.json"),
            results=results,
            notes=notes,
        ),
    )


if __name__ == "__main__":
    a, b = map(Path, sys.argv[1:])
    if (b / "inventory.json").exists():
        check(a, b)
    else:
        main(a, b)
