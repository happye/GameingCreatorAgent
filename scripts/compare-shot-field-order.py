"""Compare the same local responses under two type policies and paired batch order."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

study = runpy.run_path(str(Path(__file__).with_name("score-shot-local-fields.py")))
s = study["s"]


def compare(root, size, batch):
    entries = {}
    identity = None
    for policy in ("strict", "digits"):
        views = {}
        for order in ("forward", "reverse"):
            reverse = order == "reverse"
            modes = ("crop",) if reverse else study["MODES"]
            refs, rows, meta = study["collect"](
                root, size, batch, reverse, policy == "digits", modes
            )
            if identity is None:
                identity = meta["identity"]
            assert identity == meta["identity"]
            print(policy, order)
            scores = study["score"](refs, rows, modes)
            views[order] = dict(rows=rows, results=scores, **meta)
        changes = {}
        for key in ("combo", "damage"):
            pairs = {
                k: (row["crop"], views["reverse"]["rows"][k]["crop"])
                for k, row in views["forward"]["rows"].items()
                if refs[k][key] is not None
            }
            valid = {
                k: (a[key], b[key])
                for k, (a, b) in pairs.items()
                if not a.get("invalid") and not b.get("invalid")
            }
            changes[key] = dict(
                comparable=len(valid),
                different={k: v for k, v in valid.items() if v[0] != v[1]},
                sameWrong=[
                    k
                    for k, (a, b) in valid.items()
                    if a == b and a is not None and a != refs[k][key]
                ],
            )
            print(key, changes[key])
        entries[policy] = dict(views=views, changes=changes)
    out = Path(mkdtemp(dir=root, prefix="order-"))
    s["s"]["lib"]["save"](
        out / "order.json",
        dict(schemaVersion=1, inputs=s["sha"](root / "inputs.json"), entries=entries),
    )
    print(out)


if __name__ == "__main__":
    compare(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
