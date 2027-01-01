"""Replay real inventory binding under hypothetical splits, without creating a frozen plan."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

from gamingcreator.application.benchmark_inventory_binding import (
    derive_source_inventory,
    inventory_blockers,
    parse_inventory,
)

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))


def audit(data):
    r = parse_inventory(data)
    sources = [
        dict(id=f"trial-{i}", sha256=row["sha256"], durationUs=row["durationUs"], path=row["path"])
        for i, row in enumerate(reversed(r["sources"]))
    ]
    result = derive_source_inventory(data, sources)
    assert result["humanDecisionRequired"] and result["absenceIsNotIndependence"]
    lookup = {x["id"]: x["sha256"] for x in sources}
    evidence = {x["sourceId"]: x["sha256"] for x in r["sources"]}
    rows = []
    for pair in result["sharedFootage"]:
        a, b = pair["sourceA"], pair["sourceB"]
        assert all(
            lookup[pair["source" + k]] == evidence[pair["inventorySource" + k]] for k in "AB"
        )
        policies = {}
        for label in ("same", "split", "group", "both"):
            policy = {k: ("a", "development") for k in lookup}
            policy[b] = (
                "b" if label in ("group", "both") else "a",
                "test" if label in ("split", "both") else "development",
            )
            policies[label] = sorted(inventory_blockers(result, policy))
        assert "shared_footage_crosses_partitions" in policies["split"]
        assert "shared_footage_has_different_recording_groups" in policies["group"]
        rows.append(dict(a=lookup[a], b=lookup[b], offset=pair["offsetSeconds"], policies=policies))
    return dict(
        schemaVersion=1,
        inventory=result["reportSha256"],
        rows=rows,
        states=result["sources"],
        simulation=True,
    )


def main(root):
    ref = s["read"](root / "comparison.json")
    path = root / "inventory.json"
    assert s["sha"](path) == ref["inventory"]
    results = audit(path.read_bytes())
    assert results["rows"] and len(results["rows"]) == len(ref["results"])
    out = Path(mkdtemp(dir=root, prefix="binding-"))
    print(out)
    print(results["rows"][0]["policies"])
    s["lib"]["save"](out / "binding.json", results)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
