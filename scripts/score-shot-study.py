"""Reconcile real study receipts and optional independent offline review exports.

No credentials, model calls, source edits or writes. Location overlap is diagnostic.
"""

import argparse
import hashlib
import json
from collections import Counter
from decimal import Decimal
from itertools import combinations
from pathlib import Path
from typing import Any


def read(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict):
        raise ValueError(f"缺少记录对象 {path.name}")
    return value


def receipts(root: Path) -> dict[str, Any]:
    seen: set[str] = set()
    costs: dict[str, Decimal] = {}
    counts: Counter[str] = Counter()
    calls: Counter[str] = Counter()
    stats: dict[str, Counter[str]] = {}
    votes: dict[str, dict[str, str]] = {key: {} for key in ("one", "fixed", "reverse")}
    total = Decimal(0)
    for folder in ("deepseek11", "deepseek-groups", "deepseek-review", "text-rank"):
        directory = root / folder
        starts = {p.name.removesuffix(".begin.json") for p in directory.glob("*.begin.json")}
        ends = {p.name.removesuffix(".finish.json") for p in directory.glob("*.finish.json")}
        if not starts or starts != ends:
            raise ValueError(f"{folder} 有缺失的请求或回执，费用待核对")
        for name in sorted(ends):
            entry = read(directory / (name + ".finish.json"))
            begin = read(directory / (name + ".begin.json"))
            if folder == "deepseek-review":
                kind = name.split("-")[0]
                answers = entry["answers"]
                if (
                    set(answers) != set(begin["items"])
                    or votes[kind].keys() & answers.keys()
                    or not set(answers.values()) <= {"支持", "不符", "不确定"}
                ):
                    raise ValueError(f"{name} 选段重复、缺失或判断无效")
                votes[kind].update(answers)
                counts[kind] += begin["reservation"]["frames"]
                request_id, usage = entry["id"], entry["usage"]
            else:
                if entry["id"] != begin["id"] or entry["status"] != "completed":
                    raise ValueError(f"{name} 未完成或回执不匹配")
                meta = entry["metadata"]
                request_id, usage = meta["request_id"], meta["usage"]
                kind = folder if folder != "deepseek-groups" else name.split("-")[0]
                details = json.loads(meta["execution_details"])
                counts[kind] += details["inputFrames"]
                if folder != "text-rank":
                    events = json.loads((directory / (name + ".events.json")).read_bytes())
                    evidence = set(details["evidenceIds"])
                    cited = {ref for event in events for ref in event["evidence_ids"]}
                    if len(evidence) != details["inputFrames"] or not cited <= evidence:
                        raise ValueError(f"{name} 引用了本次未提供的图片")
                    metrics = stats.setdefault(kind, Counter())
                    metrics.update(
                        records=len(events),
                        singles=sum(len(event["evidence_ids"]) == 1 for event in events),
                        referenced=len(cited),
                        corrected=details["correctedRecords"],
                        empty=int(not events),
                        inputTokens=usage["input_tokens"],
                        cachedTokens=usage["cached_input_tokens"],
                        outputTokens=usage["output_tokens"],
                    )
            if not request_id or request_id in seen or usage["cost_cny"] is None:
                raise ValueError(f"{name} 请求重复、缺少身份或费用未知")
            seen.add(request_id)
            calls[kind] += 1
            amount = Decimal(str(usage["cost_cny"]))
            if not amount.is_finite() or amount < 0:
                raise ValueError(f"{name} 金额无效")
            total += amount
            costs[kind] = costs.get(kind, Decimal(0)) + amount
    expected = {f"S{i:02}" for i in range(1, 48)}
    if any(set(v) != expected for v in votes.values()):
        raise ValueError("三次审片没有覆盖相同的 47 个选段")
    if calls != {
        "deepseek11": 11,
        "rep2": 11,
        "rep3": 11,
        "g3": 60,
        "g5": 36,
        "g9": 20,
        "one": 47,
        "fixed": 12,
        "reverse": 12,
        "text-rank": 3,
    }:
        raise ValueError("请求数量与本轮试验不符")
    return {
        "requests": len(seen),
        "images": dict(counts),
        "analysis": stats,
        "estimatedCny": str(total),
        "costCnyByTest": {k: str(v) for k, v in costs.items()},
        "opinions": {k: dict(Counter(v.values())) for k, v in votes.items()},
        "changed": {
            a + "/" + b: sorted(i for i in expected if votes[a][i] != votes[b][i])
            for a, b in combinations(votes, 2)
        },
        "unanimous": sum(len({v[i] for v in votes.values()}) == 1 for i in expected),
    }


def locations(root: Path) -> dict[str, Any]:
    cases = json.loads((root / "cases.json").read_bytes())
    result = {}
    for trial in ("first", "rep2", "rep3"):
        raw = read(root / "text-rank" / (trial + ".input.json"))
        responses = read(root / "text-rank" / (trial + ".output.json"))["shots"]
        if raw["payload"]["lockedLines"] != [c["text"] for c in cases]:
            raise ValueError("三轮题目不一致")
        if set(responses) != {str(i + 1) for i in range(len(cases))}:
            raise ValueError("分镜条数或编号不一致")
        misses = []
        for num, case in enumerate(cases, 1):
            pick = responses[str(num)]["event"]
            if pick is None:
                misses.append(num)
                continue
            if type(pick) is not int or not 1 <= pick <= len(raw["payload"]["events"]):
                raise ValueError("引用了未提供的候选")
            ident, source, start, end, _ = raw["payload"]["events"][pick - 1]
            if ident != pick or not 1 <= source <= len(raw["sources"]):
                raise ValueError("候选与片源不一致")
            if case["source"] != raw["sources"][source - 1] or not any(
                start <= round(t / 1000) <= end for t in case["times"]
            ):
                misses.append(num)
        result[trial] = {"total": len(cases), "misses": misses, "hits": len(cases) - len(misses)}
    return result


def compare_reviews(dataset: Path, files: list[Path]) -> dict[str, Any]:
    raw = dataset.read_bytes()
    identity = hashlib.sha256(raw).hexdigest()
    manifest = json.loads(raw)
    reviews = [read(path) for path in files]
    if len(reviews) != 2 or {r["reviewer"] for r in reviews} != {"评审甲", "评审乙"}:
        raise ValueError("请分别提供评审甲和评审乙的判断")
    if manifest["schemaVersion"] != "review-1" or any(
        r["version"] != 1 or r["dataset"] != identity for r in reviews
    ):
        raise ValueError("核对页和判断文件来自不同版本")
    result = {}
    for group in ("reference", "director", "cut"):
        outstanding, disputed, agreed = [], [], []
        for item in manifest[group]:
            key = item["id"]
            a, b = (r["answers"].get(key, {}) for r in reviews)
            valid = (
                {"看到了", "这段里没有", "看不清"}
                if group == "reference"
                else {"直接对得上", "只能辅助", "不相干", "看不清"}
            )
            if a.get("vote") not in valid or b.get("vote") not in valid:
                outstanding.append(key)
            elif a["vote"] != b["vote"] or a["vote"] == "看不清":
                disputed.append(key)
            elif group == "reference" and a["vote"] == "看到了":
                if any(r.get("a") is None or not 0 <= r["a"] <= r.get("b", r["a"]) for r in (a, b)):
                    outstanding.append(key)
                elif max(a["a"], b["a"]) > min(a.get("b", a["a"]), b.get("b", b["a"])):
                    disputed.append(key)
            elif a["vote"] == "直接对得上":
                agreed.append(key)
        result[group] = {"unrated": outstanding, "checkAgain": disputed, "direct": agreed}
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("--reviews", type=Path, nargs=2)
    args = parser.parse_args()
    result = receipts(args.folder)
    result["locationOnly"] = locations(args.folder)
    if args.reviews:
        result["human"] = compare_reviews(args.folder / "review-1.json", args.reviews)
    print(json.dumps(result, ensure_ascii=False, indent=2))
