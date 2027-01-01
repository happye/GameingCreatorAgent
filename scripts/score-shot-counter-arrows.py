"""Audit individual Qwen outputs on shuffled pickup UI crops. No fallback for malformed replies."""

import runpy
import sys
from html import escape
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("probe-shot-counter-arrows.py")))
read, sha = s["read"], s["sha"]
fields = runpy.run_path(str(Path(__file__).with_name("score-shot-number-fields.py")))
longest = fields["align"]["review"]["longest"]


def reference(i):
    if i in (31, 94, 95, 144, 204, 271):
        return (65 if i == 144 else 64, None)
    if 96 <= i < 120 or i in (40, 47, 52, 38, 208, 210, 277):
        return (64, 65)
    if 153 <= i <= 174 or i in (147, 149):
        return (65, 66)
    if i in (10, 16, 21, 71, 76, 81, 125, 130, 188, 193, 247, 252):
        return (None, None)
    raise ValueError(i)


def collect(root, inputs, mode, batch, reverse, size):
    identity = None
    items = {}
    normalized = {}
    receipts = {}
    seconds = 0
    for start, ids in s["study"]["batches"](inputs["frames"], batch, reverse):
        path = root / (("reverse-" if reverse else "") + f"{size}-{mode}-{batch}-{start}.json")
        data = read(path)
        receipts[path.name] = sha(path)
        meta = data["settings"]
        assert (
            meta["inputs"] == sha(root / "inputs.json")
            and meta["form"] == mode
            and meta["ids"] == ids
        )
        assert meta["prompt"] == s["PROMPT"] + "".join(
            f"\nf{j}<__media__>" for j in range(len(ids))
        )
        ident = {k: meta[k] for k in ("model", "mmproj", "exe", "folder", "args")}
        if identity is None:
            identity = ident
        assert identity == ident
        seconds += data["seconds"]
        rows = s["parse"](data["raw"], ids)
        assert rows == data["rows"]
        fixed = s["parse"](data["raw"], ids, normalize=True)
        for j, i in enumerate(ids):
            assert inputs["frames"][str(i)]["images"][mode] == sha(root / f"{mode}-{i}.png")
            normalized[i] = None if fixed is None else (fixed[j]["left"], fixed[j]["right"])
            items[i] = None if rows is None else (rows[j]["left"], rows[j]["right"])
    return items, normalized, dict(receipts=receipts, identity=identity, seconds=seconds)


def summarize(pred):
    correct = []
    missing = []
    wrong = []
    absent = []
    failed = []
    for i, pair in pred.items():
        expect = reference(i)
        if pair is None:
            failed.append(i)
        elif expect == (None, None):
            if pair != expect:
                absent.append(i)
        elif pair == expect:
            correct.append(i)
        elif any(x is not None and x != y for x, y in zip(pair, expect, strict=True)):
            wrong.append(i)
        else:
            missing.append(i)
    return dict(
        correct=len(correct),
        wrong=sorted(wrong),
        missing=sorted(missing),
        falsePositive=sorted(absent),
        failed=sorted(failed),
        run=longest(sorted(i for i in correct if 96 <= i < 120)),
    )


def main(root, folder, *arms):
    inputs = read(root / "inputs.json")
    mapping = read(root / "mapping.json")
    assert mapping["input"] == sha(root / "inputs.json") and inputs["readback"] == sha(
        folder / "readback.json"
    )
    frames = mapping["frames"]
    assert len(set(frames)) == len(frames) in (12, 48)
    denominator = sum(reference(i) != (None, None) for i in frames)
    rows = read(folder / "readback.json")["rows"]
    methods = {}
    meta = {}
    for name in ("original", "phase"):
        methods[name] = {}
        for i in frames:
            result = fields["decide"](rows[i], {}, name)
            methods[name][i] = tuple(
                int(result[k]) if result[k] else None for k in ("left", "right")
            )
    for arm in arms:
        size, mode, batch, order = arm.split("-")
        assert order in ("forward", "reverse")
        choices, fixed, meta[arm] = collect(
            root, inputs, mode, int(batch), order == "reverse", size
        )
        methods[arm] = {frames[j]: pair for j, pair in choices.items()}
        methods[arm + "-digits"] = {frames[j]: pair for j, pair in fixed.items()}
    scores = {}
    for k, pred in methods.items():
        assert set(pred) == set(frames)
        scores[k] = summarize(pred)
        print(k, scores[k], round(meta.get(k, {}).get("seconds", 0), 2))
    out = Path(mkdtemp(dir=root, prefix="audit-"))
    s["r"]["lib"]["save"](
        out / "audit.json",
        dict(
            schemaVersion=1,
            mapping=sha(root / "mapping.json"),
            meta=meta,
            results=methods,
            scores=scores,
        ),
    )
    html = [
        '<!doctype html><meta charset="utf-8"><title>箭头读数逐帧复核</title><style>body{background:#112131;color:#fff;font:16px/1.6 system-ui}table{border-collapse:collapse}td,th{padding:6px 14px;border:1px solid #345}th{position:sticky;top:0;background:#1f4156}a{color:#adf}.bad{background:#683e38}img{display:block}</style><h2>箭头读数逐帧复核</h2><p>帧号从零开始。点原图看三倍尺寸。橙色表示与开发参考不符。空表示未读到数字，格式错单独列出。</p><table><tr><th>帧</th><th>原图</th><th>参考</th>'
    ]
    labels = {"original": "分栏", "phase": "分栏与整行"}
    for a in arms:
        size, mode, batch, order = a.split("-")
        labels[a] = (
            size
            + (" 原图" if mode == "native" else " 放大")
            + (" 倒序" if order == "reverse" else "")
            + " 每批"
            + batch
        )
        labels[a + "-digits"] = labels[a] + " 数字转换"
    html.extend(
        "<th>"
        + escape(labels[k])
        + "<br>读对 "
        + str(scores[k]["correct"])
        + f"/{denominator}</th>"
        for k in methods
    )
    for i in sorted(frames):
        j = frames.index(i)
        html.append(
            f'<tr><td>{i}</td><td><a href="../large-{j}.png"><img src="../native-{j}.png" width="180" height="50" alt="第 {i} 帧"></a></td>'
        )
        for pair in [reference(i)] + [x[i] for x in methods.values()]:
            text = (
                "格式错"
                if pair is None
                else " → ".join("空" if v is None else str(v) for v in pair)
            )
            html.append(
                '<td class="' + ("bad" if pair != reference(i) else "ok") + '">' + text + "</td>"
            )
        html.append("</tr>")
    (out / "index.html").write_text("".join(html) + "</table>", encoding="utf-8")
    print(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), *sys.argv[3:])
