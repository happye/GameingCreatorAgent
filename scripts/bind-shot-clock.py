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


def spoken_amount(value):
    """Cardinal reading for positive HUD integers below ten thousand."""
    if not 0 < value < 10000:
        return None
    result = ""
    zero = False
    for unit, place in [(1000, "千"), (100, "百"), (10, "十"), (1, "")]:
        digit, value = divmod(value, unit)
        if digit:
            if zero:
                result += "零"
            if not (unit == 10 and digit == 1 and not result):
                result += "零一二三四五六七八九"[digit]
            result += place
            zero = False
        elif result:
            zero = True
    return result


def number_times(words, value, start, end):
    import re

    digits = "零一二三四五六七八九十百千万亿0123456789"
    text = ""
    clock = []
    for word in words:
        token = word["text"].replace("两", "二").replace("兩", "二")
        text += token
        clock.extend([(float(word["start"]), float(word["end"]))] * len(token))
    allowed = {value, spoken_amount(int(value))}
    results = []
    for m in re.finditer(f"[{digits}]+", text):
        if m[0] not in allowed:
            continue
        a, b = clock[m.start()][0], clock[m.end() - 1][1]
        if start <= a < b <= end:
            results.append((a, b))
    return results


def numeric_cue(text, label):
    import re

    pair = re.fullmatch(r"飘字([1-9]\d*)，血量([1-9]\d*)", label)
    line = text.strip().rstrip("。！!")
    combo = re.fullmatch(r"连击([1-9]\d*)，累计伤害([1-9]\d*)", label)
    if combo:
        spoken = re.fullmatch(
            r"(?:打到|再看|打出|达到|这里是|注意看，)?([1-9]\d*)连击，"
            r"(?:累计伤害|总伤害)(?:是|为|达到|到了|已经到了)?([1-9]\d*)点?",
            line,
        )
        return spoken[1] if spoken and spoken.groups() == combo.groups() else None
    if not pair:
        return None
    if line.removeprefix("看这里，") == label:
        return "飘字"
    # Require two explicit fields in one affirmative clause, without extra amounts.
    spoken = re.fullmatch(
        r"(?:(?:再看)?(?:这|那|第[一二三四五六七八九十])(?:一?击|一?次|招|一下)，?)?"
        r"(?:扣了|扣掉|掉了|损失了|受到|打出)([1-9]\d*)点(?:血量|血|伤害)?，"
        r"(?:血量|生命值|血条)(?:还剩|剩下|降到|降至|剩)([1-9]\d*)(?:点)?",
        line,
    )
    if spoken and spoken.groups() == pair.groups():
        return spoken[1]
    return None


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
        result_times = {}
        start = 0
        for i, span in enumerate(receipt["captionSpans"]):
            end = span["endSample"] / rate
            if vision.get("kind") in ("popup", "combo"):
                # One complete pair on one line; a shared digit or noun is not a match.
                cue = numeric_cue(span["text"], label)
                terms = [cue] if cue else []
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
                    if vision.get("kind") in ("popup", "combo") and term.isdigit():
                        times = number_times(words, term, start, end)
                        result = number_times(
                            words,
                            label.split("累计伤害" if vision["kind"] == "combo" else "血量")[1],
                            start,
                            end,
                        )
                        if len(times) != 1 or len(result) != 1 or times[0][1] > result[0][0]:
                            continue
                        result_times[i] = result[0]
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
                        "fieldKind": vision["kind"],
                        **(
                            {
                                "spokenLine": receipt["captionSpans"][i]["text"].strip(),
                                "resultStart": result_times[i][0],
                                "resultEnd": result_times[i][1],
                            }
                            if i in result_times
                            else {}
                        ),
                        "previousUs": r["previousUs"],
                        "followingUs": r["followingUs"],
                    }
                    if vision.get("kind") in ("popup", "combo")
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
    parser.add_argument(
        "--inset",
        action="store_true",
        help="Attach the verified numeric crop during spoken results",
    )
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
        if opts.inset:
            import base64

            for target_row in targets:
                if "resultEnd" not in target_row:
                    continue
                evidence = next(
                    s["confirmed"][target_row["reading"]]
                    for s in vision["sources"]
                    if s["sha"] == target_row["sha"]
                )
                crop = Path(evidence["file"])
                if crop.stat().st_size > 250000 or digest(crop) != target_row["image"]:
                    raise ValueError("Invalid numeric crop")
                target_row["cropPng"] = base64.b64encode(crop.read_bytes()).decode("ascii")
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
