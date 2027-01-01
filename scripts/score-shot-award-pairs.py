"""Compare model decisions against parsed ordered item counts on controlled observation wording."""

import re
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("score-shot-award.py")))
read, sha = s["read"], s["sha"]
ITEM = re.compile(r"物品提示“([^”]+)”，随后计数从(\d+)变成(\d+)。")
REQUEST = re.compile(r"(?:获得)?([^，]+?)，?计数从(\d+)变成(\d+)")


def supports(query, record):
    observed = ITEM.fullmatch(record)
    requested = REQUEST.fullmatch(query)
    if not observed or not requested:
        return False
    return requested.groups() == observed.groups()


def main(root, path):
    f = root / "sentences.json"
    rows = read(f)["rows"]
    model = s["predictions"](root, path, "binary")
    checks = [supports(t["claim"], t["obs"]) for t in rows]
    by_kind = {}
    for k in sorted({t["key"] for t in rows}):
        ids = [i for i, t in enumerate(rows) if t["key"] == k]
        by_kind[k] = dict(
            n=len(ids),
            model=sum(model["pred"][i] == 1 for i in ids),
            invalid=sum(model["pred"][i] is None for i in ids),
            literal=sum(checks[i] for i in ids),
        )
    print(by_kind, model["seconds"])
    out = Path(mkdtemp(dir=root, prefix="pairs-"))
    s["pr"]["save"](
        out / "result.json",
        dict(schemaVersion=1, input=sha(f), model=model, summary=by_kind, literal=checks),
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
