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


def cue_matches(text, label):
    """Only literal cue spans; avoid matching across punctuation or on a bare digit."""
    import re

    return sorted(
        {
            label[i:j]
            for i in range(len(label))
            for j in range(i + 2, len(label) + 1)
            if label[i:j] in text and re.search(r"[一-鿿A-Za-z]", label[i:j])
        },
        key=lambda t: (-len(t), t),
    )


def sentence_targets(vision, timing, receipt):
    words = timing["result"]["words"]
    rate = receipt["audio"]["sampleRate"]
    targets = []
    gaps = []
    for label in vision["labels"]:
        candidates = [
            (s["sha"], s["confirmed"][label])
            for s in vision["sources"]
            if label in s.get("confirmed", {})
        ]
        matches = []
        start = 0
        for i, span in enumerate(receipt["captionSpans"]):
            end = span["endSample"] / rate
            if vision.get("kind") == "popup":
                # One complete pair on one line; a shared digit or noun is not a match.
                terms = (
                    ["飘字"]
                    if span["text"].strip(" 。！!").removeprefix("看这里，") == label
                    else []
                )
            else:
                terms = cue_matches(span["text"], label)
            if terms:
                reason = "未复核到唯一原片" if len(candidates) != 1 else "未识别到唯一词音"
                for term in terms:
                    # Clip boundary jitter only when the word midpoint is inside the sentence.
                    times = [
                        (max(a, start), min(b, end))
                        for a, b in occurrences(words, term)
                        if start <= (a + b) / 2 < end and a >= start - 0.12 and b <= end + 0.12
                    ]
                    if len(times) == 1 and len(candidates) == 1:
                        matches.append((len(set("".join(terms))), i, term, times[0]))
                        break
                else:
                    gaps.append(dict(sentence=i + 1, label=label, reason=reason))
            start = end
        if not matches:
            continue
        # Never spend the same anchor twice. Keep the sentence with more context.
        matches.sort(key=lambda x: -x[0])
        if len(matches) > 1 and matches[0][0] == matches[1][0]:
            gaps.extend(
                dict(sentence=i + 1, label=label, reason="同一画面匹配多句")
                for _, i, _, _ in matches
            )
            continue
        gaps.extend(
            dict(sentence=i + 1, label=label, reason="已用于线索更完整的句子")
            for _, i, _, _ in matches[1:]
        )
        _, i, term, (a, b) = matches[0]
        sha, r = candidates[0]
        if r["tags"] != [label] or digest(Path(r["file"])) != r["sha256"]:
            raise ValueError("Review mismatch")
        targets.append(
            dict(
                sentence=i + 1,
                term=term,
                start=a,
                end=b,
                sha=sha,
                anchorUs=r["us"],
                image=r["sha256"],
                **(
                    {
                        "reading": label,
                        "previousUs": r["previousUs"],
                        "followingUs": r["followingUs"],
                    }
                    if vision.get("kind") == "popup"
                    else {}
                ),
            )
        )
    return targets, gaps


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
    if opts.term == "*":
        targets, gaps = sentence_targets(vision, timing, b)
        record = dict(
            schemaVersion=2,
            job=job,
            receipt=digest(target),
            targets=targets,
            gaps=gaps,
            vision=digest(opts.vision),
            words=digest(opts.words),
        )
    else:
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
    if "targets" in record:
        print(
            [(t["sentence"], t["term"], t["start"], t["anchorUs"]) for t in targets],
            len(gaps),
            "pending",
        )
    else:
        print(record["term"], record["start"], record["end"], record["anchorUs"])


if __name__ == "__main__":
    main()
