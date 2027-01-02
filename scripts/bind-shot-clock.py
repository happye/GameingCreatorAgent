"""Bind reviewed local visual evidence to a verified narration, without manual timecodes."""

import argparse
import json
import runpy
from pathlib import Path

index = runpy.run_path(str(Path(__file__).with_name("index-shot-evidence.py")))
read = index["read_verified"]
digest = index["digest"]


def occurrences(words, term):
    hits = []
    for i, first in enumerate(words):
        text = ""
        for word in words[i:]:
            text += word["text"]
            if text == term:
                hits.append((float(first["start"]), float(word["end"])))
                break
            if not term.startswith(text):
                break
    return hits


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vision", type=Path)
    parser.add_argument("words", type=Path)
    parser.add_argument("term")
    parser.add_argument("output", type=Path)
    parser.add_argument("--job", help="Use an identical waveform from another saved version")
    parser.add_argument(
        "--studio", action="store_true", help="Make the result available in this local Studio"
    )
    opts = parser.parse_args()
    vision, timing = read(opts.vision), read(opts.words)
    if not opts.term or opts.term not in vision["focus"]:
        raise ValueError("The spoken term must be in the visual query")
    root = Path(".cache/workspace/creations/jobs")
    import re

    job = opts.job or timing["job"]
    if not all(re.fullmatch("[0-9a-f]{32}", x) for x in (job, timing["job"])):
        raise ValueError("Invalid job")
    source = root / timing["job"] / "result/receipt.json"
    target = root / job / "result/receipt.json"
    a, b = [json.loads(p.read_bytes()) for p in (source, target)]
    if (
        digest(source) != timing["receipt"]
        or a["jobId"] != timing["job"]
        or b["jobId"] != job
        or a["projectId"] != b["projectId"]
        or a["textSha256"] != b["textSha256"]
        or a["wavSha256"] != b["wavSha256"]
        or digest(target.with_name("narration.wav")) != b["wavSha256"]
    ):
        raise ValueError("Narration identity mismatch")
    hits = occurrences(timing["result"]["words"], opts.term)
    choices = [s for s in vision["sources"] if "anchorUs" in s]
    if len(hits) != 1 or not choices:
        raise ValueError("No unique speech occurrence or no reviewed frame")
    pick = max(choices, key=lambda s: len(index["strongest"](s["fine"], vision["focus"])))
    review = pick["review"]
    if (
        review["us"] != pick["anchorUs"]
        or vision["focus"] not in review["tags"]
        or digest(Path(review["file"])) != review["sha256"]
    ):
        raise ValueError("Review mismatch")
    record = dict(
        schemaVersion=1,
        term=opts.term,
        job=job,
        receipt=digest(target),
        sha=pick["sha"],
        start=hits[0][0],
        end=hits[0][1],
        anchorUs=pick["anchorUs"],
        image=review["sha256"],
        vision=digest(opts.vision),
        words=digest(opts.words),
    )
    index["save"](opts.output, record)
    if opts.studio:
        import hashlib

        key = hashlib.sha256(
            json.dumps([b["projectId"], b["wavSha256"], b["textSha256"]]).encode()
        ).hexdigest()
        cache = root.parent / "shot-evidence" / key
        cache.mkdir(parents=True, exist_ok=True)
        path = cache / (digest(opts.output) + ".json")
        if not path.exists():
            index["save"](path, record)
    print(record["term"], record["start"], record["end"], record["anchorUs"])


if __name__ == "__main__":
    main()
