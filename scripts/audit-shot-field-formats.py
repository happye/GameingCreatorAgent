"""V04 offline response replay. Preserve only unambiguous positional evidence."""

import json
import re
import runpy
import sys
from collections import Counter
from pathlib import Path
from tempfile import mkdtemp

m = runpy.run_path(str(Path(__file__).with_name("compare-shot-local-fields.py")))
s = m["s"]


def unique(pairs):
    if len(dict(pairs)) != len(pairs):
        raise ValueError("duplicate key")
    return dict(pairs)


def isolated(raw, ids):
    try:
        rows = json.loads(
            re.sub(r"^\s*```(?:json)?\s*|\s*```\s*$", "", raw), object_pairs_hook=unique
        )
    except ValueError:
        return None
    if type(rows) is not list or len(rows) != len(ids):
        return None
    if any(type(row) is not dict or row.get("id") != f"f{j}" for j, row in enumerate(rows)):
        return None
    out = []
    for j, row in enumerate(rows):
        check = m["parse"](json.dumps([{**row, "id": "f0"}]), [ids[j]], True)
        out.append({**check[0], "id": row["id"]} if check else None)
    return out


def audit(roots):
    counts = Counter()
    manifest = {}
    recovered = []
    for root in roots:
        data = s["read"](root / "inputs.json")
        for file in sorted(root.glob("*4b-*-6-*.json")):
            x = s["read"](file)
            info = x["settings"]
            assert info["inputs"] == s["sha"](root / "inputs.json")
            ids = info["ids"]
            assert len(ids) == len(set(ids)) and all(str(i) in data["frames"] for i in ids)
            assert info["prompt"] == m["PROMPT"] + "".join(
                f"\nf{j}<__media__>" for j in range(len(ids))
            )
            strict = m["parse"](x["raw"], ids)
            assert strict == x["rows"]
            digits = m["parse"](x["raw"], ids, True)
            isolated_rows = isolated(x["raw"], ids)
            assert not digits or isolated_rows == digits
            counts.update(
                dict(
                    batches=1,
                    images=len(ids),
                    strictInvalid=int(strict is None),
                    digitsInvalid=int(digits is None),
                    strictRows=len(strict or []),
                    digitsRows=len(digits or []),
                    isolatedRows=sum(v is not None for v in isolated_rows or []),
                )
            )
            manifest[root.name + "/" + file.name] = s["sha"](file)
            if not digits and isolated_rows:
                recovered.append(dict(root=root.name, file=file.name, ids=ids, rows=isolated_rows))
    assert counts["batches"] == len(manifest) > 0
    out = Path(mkdtemp(dir=roots[0].parent, prefix="formats-"))
    s["s"]["lib"]["save"](
        out / "formats.json",
        dict(schemaVersion=1, counts=dict(counts), manifest=manifest, recovered=recovered),
    )
    print(counts, out)
    for x in recovered:
        print(x["file"], [(i, row is not None) for i, row in zip(x["ids"], x["rows"], strict=True)])


if __name__ == "__main__":
    audit(list(map(Path, sys.argv[1:])))
