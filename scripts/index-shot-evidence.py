"""Offline source-clock visual indexing. Only explicit local sources, no network."""

import argparse
import hashlib
import json
import subprocess
from pathlib import Path

import av


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def save(path, data):
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode()
    path.write_bytes(raw)
    path.with_suffix(path.suffix + ".sha256").write_text(hashlib.sha256(raw).hexdigest())


def frames(path, folder, fps, windows=None):
    encoder = av.CodecContext.create("mjpeg", "w")
    encoder.width, encoder.height, encoder.pix_fmt = 768, 432, "yuvj420p"
    from fractions import Fraction

    encoder.time_base = Fraction(1, 30)
    result = []
    with av.open(str(path)) as container:
        video = container.streams.video[0]
        video.thread_type = "AUTO"
        last = None
        for frame in container.decode(video):
            if frame.pts is None:
                continue
            us = round(frame.pts * frame.time_base * 1000000)
            if windows and not any(a <= us < b for a, b in windows):
                continue
            if last is not None and us - last < 1000000 / fps - 2:
                continue
            last = us
            file = folder / f"{us}.jpg"
            pic = frame.reformat(width=768, height=432, format="yuvj420p")
            pic.time_base = encoder.time_base
            pic.pts = len(result)
            file.write_bytes(bytes(encoder.encode(pic)[0]))
            result.append(dict(us=us, file=str(file), sha256=digest(file)))
    return result


def parse_votes(raw, size, labels):
    try:
        result = json.loads(raw[raw.index("{") : raw.rindex("}") + 1])
    except (ValueError, TypeError):
        return [None] * size
    if not isinstance(result, dict):
        return [None] * size
    votes = []
    for i in range(1, size + 1):
        keys = [k for k in (str(i), f"图{i}") if k in result]
        ids = result[keys[0]] if len(keys) == 1 else None
        valid = isinstance(ids, list) and all(type(k) is int and 1 <= k <= len(labels) for k in ids)
        votes.append([labels[k - 1] for k in ids] if valid else None)
    return votes


def infer(args, batch, labels, folder, name):
    prompt = (
        "逐图独立判断，禁止按相邻图补全。只选本图清楚可见的项目，可多选，没看到写空数组。"
        "只输出JSON对象，键为图号，值为项目编号数组。项目："
        + "，".join(f"{i + 1}={label}" for i, label in enumerate(labels))
    )
    cmd = args.copy()
    for i, item in enumerate(batch):
        prompt += f"\n图{i + 1}<__media__>"
        cmd.extend(["--image", item["file"]])
    proc = subprocess.run([*cmd, "-p", prompt], capture_output=True, timeout=180)
    raw = proc.stdout.decode("utf8", "replace").strip()
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode("utf8", "replace")[-500:])
    for item, tags in zip(batch, parse_votes(raw, len(batch), labels), strict=True):
        item["tags"] = tags
    save(folder / f"{name}.json", dict(schemaVersion=1, prompt=prompt, raw=raw, rows=batch))
    print(name, raw[:150], flush=True)


def read_verified(path):
    if digest(path) != path.with_suffix(path.suffix + ".sha256").read_text():
        raise ValueError(f"Record changed: {path}")
    return json.loads(path.read_bytes())


def strongest(rows, focus):
    groups = []
    for row in rows:
        if focus not in (row["tags"] or []):
            continue
        if not groups or row["us"] - groups[-1][-1]["us"] > 200000:
            groups.append([])
        groups[-1].append(row)
    group = max(groups, key=len, default=[])
    return group if len(group) >= 2 else []


def review_batch(args, source, labels, path, folder, prior):
    """Probe the densest neighbourhood per label. Preserve already reviewed records."""
    pending = {}
    source["confirmed"] = {}
    for label in labels:
        if prior and prior.get("review", {}).get("tags") == [label] and "anchorUs" in prior:
            evidence = prior["review"]
            if digest(Path(evidence["file"])) != evidence["sha256"]:
                raise ValueError("Source frame changed")
            source["confirmed"][label] = evidence
            continue
        hits = [r["us"] for r in source["coarse"] if label in (r["tags"] or [])]
        if hits:
            center = max(hits, key=lambda t: sum(abs(t - u) <= 1000000 for u in hits))
            pending[label] = (center - 500000, center + 500000)
    if not pending:
        return
    fine = frames(path, folder, 6, list(pending.values()))
    source["fine"] = fine
    for label, (a, b) in pending.items():
        batch = [dict(r) for r in fine if a <= r["us"] < b]
        if not batch:
            continue
        key = str(labels.index(label))
        infer(args, batch, [label], folder, "local-" + key)
        group = strongest(batch, label)
        if group:
            single = group[len(group) // 2].copy()
            infer(args, [single], [label], folder, "verify-" + key)
            if single["tags"] == [label]:
                source["confirmed"][label] = single


def runner(settings):
    args = settings["args"]
    if Path(args[0]).resolve() != Path(".tools/llama-b13335-vulkan/llama-mtmd-cli.exe").resolve():
        raise ValueError("Only the project offline vision runner is supported")
    if any(
        not Path(args[i]).resolve().is_relative_to(Path(".cache/models").resolve()) for i in (3, 5)
    ):
        raise ValueError("Use a local model")
    if (
        args[6:]
        != [
            "-ngl",
            "99",
            "-c",
            "8192",
            "--image-max-tokens",
            "256",
            "--temp",
            "0",
            "--seed",
            "42",
            "-n",
            "360",
            "--perf",
        ]
        or args[2] != "-m"
        or args[4] != "--mmproj"
    ):
        raise ValueError("Unexpected runner settings")
    for i, key in ((0, "exe"), (3, "model"), (5, "mmproj")):
        if digest(Path(args[i])) != settings[key]:
            raise ValueError(key)
    if args[1] != "--offline":
        raise ValueError("offline required")
    return args


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("settings", type=Path)
    p.add_argument("out", type=Path)
    p.add_argument("videos", nargs="+", type=Path)
    p.add_argument("--labels", required=True)
    p.add_argument("--focus", required=True, help="Label or * for all labels")
    p.add_argument("--reuse", type=Path)
    p.add_argument(
        "--contrast", action="store_true", help="Individually check one sample per detected class"
    )
    opts = p.parse_args()
    settings = json.loads(opts.settings.read_bytes())["settings"]
    args = runner(settings)
    opts.out.mkdir(exist_ok=False)
    labels = opts.labels.split(",")
    if opts.focus != "*" and opts.focus not in labels:
        raise ValueError("Unknown focus")
    report = dict(schemaVersion=1, settings=settings, labels=labels, focus=opts.focus, sources=[])
    cached = read_verified(opts.reuse / "index.json") if opts.reuse else None
    if cached and (cached["settings"] != settings or cached["labels"] != labels):
        raise ValueError("Different model or prompt")
    for path in opts.videos:
        sha = digest(path)
        folder = opts.out / sha[:12]
        folder.mkdir()
        source = dict(sha=sha, name=path.name)
        report["sources"].append(source)
        if cached:
            base = next(x for x in cached["sources"] if x["sha"] == sha)
            coarse = []
            for i in range(0, len(base["coarse"]), 6):
                raw_file = opts.reuse / sha[:12] / f"coarse-{i}.json"
                if not raw_file.exists():
                    for row in base["coarse"][i : i + 6]:
                        if digest(Path(row["file"])) != row["sha256"]:
                            raise ValueError("Cached frame changed")
                        coarse.append(row)
                    continue
                part = read_verified(raw_file)
                batch = part["rows"]
                if batch != base["coarse"][i : i + 6]:
                    raise ValueError("Frame identity mismatch")
                for row, tags in zip(
                    batch, parse_votes(part["raw"], len(batch), labels), strict=True
                ):
                    if digest(Path(row["file"])) != row["sha256"]:
                        raise ValueError("Frame bytes changed")
                    coarse.append(dict(row, tags=tags))
        else:
            coarse = frames(path, folder, 1)
            for i in range(0, len(coarse), 6):
                infer(args, coarse[i : i + 6], labels, folder, f"coarse-{i}")
        source["coarse"] = coarse
        if opts.contrast:
            compared = set()
            for k, label in enumerate([*labels, None]):
                matches = [
                    r for r in coarse if (label in (r["tags"] or []) if label else r["tags"] == [])
                ]
                if not matches:
                    continue
                item = matches[len(matches) // 2].copy()
                if item["sha256"] not in compared:
                    infer(args, [item], labels, folder, f"contrast-{k}")
                    compared.add(item["sha256"])
        if opts.focus == "*":
            review_batch(args, source, labels, path, folder, base if cached else None)
            save(opts.out / "index.json", report)
            continue
        hits = [r["us"] for r in coarse if opts.focus in (r["tags"] or [])]
        if hits:
            fine = frames(path, folder, 6, [(t - 750000, t + 750000) for t in hits])
            source["fine"] = fine
            for i in range(0, len(fine), 6):
                infer(args, fine[i : i + 6], labels, folder, f"fine-{i}")
            group = strongest(fine, opts.focus)
            if group:
                single = group[len(group) // 2].copy()
                infer(args, [single], [opts.focus], folder, "single")
                source["review"] = single
                if opts.focus in (single["tags"] or []):
                    source["anchorUs"] = single["us"]
        save(opts.out / "index.json", report)


if __name__ == "__main__":
    main()
