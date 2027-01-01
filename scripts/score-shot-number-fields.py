"""Compare field variants on the identical output frames and word windows."""

import re
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

align = runpy.run_path(str(Path(__file__).with_name("align-shot-number-speech.py")))
read, sha = align["read"], align["sha"]
lib = align["review"]["r"]["lib"]
single = align["review"]["r"]["score"]["single"]


def parse(lines):
    return single(x.strip() for x in lines if re.fullmatch(r"[0-9]{2}", x.strip()))


def read_line(row):
    values = set()
    for texts in row["ocr"].get("line", {}).values():
        for text in texts:
            numbers = re.findall(r"[0-9]+", text)
            if len(numbers) == 2 and all(len(n) == 2 for n in numbers):
                values.add(tuple(numbers))
    if len(values) != 1:
        return None
    a, b = values.pop()
    return (a, b) if int(b) == int(a) + 1 else None


def decide(row, extra, mode):
    if mode in ("line", "merge", "phase"):
        pair = read_line(row)
        old = (row["left"], row["right"])
        if mode == "line":
            a, b = pair or (None, None)
        elif mode == "phase" and row["name"]:
            a, b = None, None
        elif pair and all(
            not original or original == new for original, new in zip(old, pair, strict=True)
        ):
            a, b = pair
        elif pair:
            a, b = None, None
        else:
            a, b = old
        return dict(row, left=a, right=b)
    values = {}
    for side in ("left", "right"):
        base = row[side]
        gray, white = [parse(extra.get(m, {}).get(side, [])) for m in ("gray", "white")]
        values[side] = {
            "original": base,
            "gray": gray,
            "white": white,
            "fill": base or single([gray, white]),
            "agree": base or (gray if gray == white else None),
            "consensus": single([base, gray, white]),
        }[mode]
    return dict(row, **values)


def evaluate(rows, events, spoken, key):
    results = {}
    for kind in ["total", "change"]:
        meta = spoken["results"][key + "-" + kind]["metrics"]
        metrics = []
        for e, m in zip(events, meta, strict=True):
            c = align["claim"](rows, e, kind, m["begin"], m["end"])
            label_frames = [x - e["lo"] for x in e["names"]]
            c["onLabel"] = sorted(set(c["valid"] + c["other"]) & set(label_frames))
            metrics.append(c)
        results[kind] = metrics
    return results


def main(field, page, voice, *folders):
    study = read(page / "review.json")
    spoken = read(voice / "report.json")
    assert spoken["review"] == sha(page / "review.json")
    assert study["readback"] == [sha(f / "readback.json") for f in folders]
    results = {}
    for key in ("normal", "slow"):
        extra = read(field / (key + ".json"))
        f = next(f for f in folders if sha(f / "readback.json") == extra["readback"])
        data = read(f / "readback.json")
        assert extra["video"] == data["inputs"][key] == study["variants"][key]["meta"]["sha"]
        events = study["variants"][key]["events"]
        rows = [x for x in data["rows"] if x["video"] == key]
        results[key] = {}
        for mode in [
            "original",
            "gray",
            "white",
            "fill",
            "agree",
            "consensus",
            "line",
            "merge",
            "phase",
        ]:
            adjusted = [decide(x, y, mode) for x, y in zip(rows, extra["rows"], strict=True)]
            report = evaluate(adjusted, events, spoken, key)
            results[key][mode] = report
            if mode == "original":
                for kind, items in report.items():
                    for c, m in zip(
                        items, spoken["results"][key + "-" + kind]["metrics"], strict=True
                    ):
                        assert all(c[k] == v for k, v in m.items() if k != "text")
            print(
                key,
                mode,
                *[
                    (
                        [x["run"] for x in ms],
                        sum(len(x["other"]) for x in ms),
                        sum(len(x["onLabel"]) for x in ms),
                    )
                    for ms in report.values()
                ],
            )
    out = Path(mkdtemp(dir=field, prefix="score-"))
    lib["save"](
        out / "scores.json",
        dict(
            schemaVersion=1,
            inputs={key: sha(field / (key + ".json")) for key in results},
            voice=sha(voice / "report.json"),
            results=results,
        ),
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
