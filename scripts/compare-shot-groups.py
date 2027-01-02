"""Score matching local single and grouped observations without rerunning inference."""

import argparse
import json
import runpy
from pathlib import Path

vision = runpy.run_path(str(Path(__file__).with_name("index-shot-evidence.py")))


def score(rows):
    result = {}
    for mode in ("group", "single"):
        valid = [r for r in rows if r[mode] is not None]
        result[mode] = {
            "exact": sum(set(r[mode]) == set(r["expected"]) for r in valid),
            "missedLabels": sum(len(set(r["expected"]) - set(r[mode])) for r in valid),
            "extraLabels": sum(len(set(r[mode]) - set(r["expected"])) for r in valid),
            "invalid": len(rows) - len(valid),
        }
    result["total"] = len(rows)
    result["changed"] = sum(r["group"] != r["single"] for r in rows)
    return result


def compare(folder, reference, infer_missing=False):
    read = vision["read_verified"]
    data = read(folder / "result.json")
    labels = data["labels"]
    args = None
    rows = []
    for i, (frame, target) in enumerate(zip(data["rows"], reference, strict=True)):
        if type(target) is not int or not 0 <= target <= len(labels):
            raise ValueError("Expected zero or a label ID")
        if i % 4 == 0:
            group = read(folder / f"burst-{i}.json")
        path = folder / f"indiv-{i}.json"
        if infer_missing and not path.exists() and not path.with_suffix(".json.sha256").exists():
            if vision["digest"](Path(frame["file"])) != frame["sha256"]:
                raise ValueError("Frame changed")
            if args is None:
                args = vision["runner"](data["settings"])
            vision["infer"](args, [dict(frame)], labels, folder, path.stem)
        individual = read(path)
        (one,) = individual["rows"]
        if (
            group["rows"][i % 4] != frame
            or group["prompt"].split("\n")[0] != individual["prompt"].split("\n")[0]
            or frame["sha256"] != one["sha256"]
            or frame["us"] != one["us"]
            or vision["digest"](Path(frame["file"])) != frame["sha256"]
        ):
            raise ValueError(f"Unpaired input at {folder} row {i}")
        rows.append(
            dict(
                us=frame["us"],
                sha256=frame["sha256"],
                expected=[labels[target - 1]] if target else [],
                group=frame["tags"],
                single=one["tags"],
            )
        )
    return dict(source=data["source"], rows=rows, metrics=score(rows))


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    parser.add_argument("output", type=Path)
    parser.add_argument("--infer-missing", action="store_true", help="Run missing singles locally")
    args = parser.parse_args()
    reference = args.root / "reference.json"
    sources = {}
    for key, targets in json.loads(reference.read_bytes()).items():
        sources[key] = compare(args.root / key / "classification", targets, args.infer_missing)
        print(key, sources[key]["metrics"])
    total = score([row for s in sources.values() for row in s["rows"]])
    print(total)
    vision["save"](
        args.output,
        dict(
            schemaVersion=1,
            referenceSha256=vision["digest"](reference),
            sources=sources,
            metrics=total,
        ),
    )


if __name__ == "__main__":
    main()
