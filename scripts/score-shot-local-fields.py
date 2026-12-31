"""Compare complete local field receipts with references, including abstentions and empty controls."""

import runpy
import sys
from html import escape
from pathlib import Path
from tempfile import mkdtemp

m = runpy.run_path(str(Path(__file__).with_name("compare-shot-local-fields.py")))
s = m["s"]
MODES = ("full", "crop", "large")

# Visual development labels from the crop contact sheet. No inference across glare.
HARD_COMBO = (
    (None, 2, 2, 2, 2, 2, 3, 3),
    (3, 4, 4, 5, 5, 5, 5, 5),
    (5, 5, 5, 5, 5, 5, 5, 5),
    (5, 5, 5, 5, 6, 6, 6, 6),
    (6, 6, 6, 6, 7, 7, 7, 7),
    (7, 3, 5, 5, 5, 5, 5, 7),
    (None, 7, 7, 12, None, 12, 12, 12),
)


def collect(root, size, batch, reverse=False, allow_digits=False, modes=MODES, isolate=False):
    data = s["read"](root / "inputs.json")
    assert data["numbers"] == s["sha"](root.parent / "numbers.json")
    frames = data["frames"]
    if data.get("reference"):
        assert data["source"] == "b23d2bd3369f735bd7db076da14a980da58d2897f03f7baba4849fe489fed8bb"
        assert (
            s["sha"](root / "inputs.json")
            == "4a012bbd618e58708dd8e3317ee40ba2159abc4995854dc8cfae9fbc7b180c6c"
        )
        ids = sorted((k for k, v in frames.items() if not v["absent"]), key=int)
        for k, value in zip(ids, (v for group in HARD_COMBO for v in group), strict=True):
            frames[k]["combo"] = value
    model = None
    receipts = {}
    rows = {k: {} for k in frames}
    times = {}
    prefix = "reverse-" if reverse else ""
    for start, reference in m["batches"](frames, batch, reverse):
        for mode in modes:
            file = root / f"{prefix}{size}-{mode}-{batch}-{start}.json"
            x = s["read"](file)
            receipts[file.name] = s["sha"](file)
            info = x["settings"]
            assert info["inputs"] == s["sha"](root / "inputs.json") and info["form"] == mode
            identity = {k: info[k] for k in ("model", "mmproj", "exe", "folder", "args")}
            if model is None:
                model = identity
            assert model == identity
            assert info["ids"] == reference
            assert info["prompt"] == m["PROMPT"] + "".join(
                f"\nf{j}<__media__>" for j in range(len(reference))
            )
            assert x["rows"] == m["parse"](x["raw"], reference)
            parsed = m["parse"](x["raw"], reference, allow_digits)
            if isolate and parsed is None:
                assert allow_digits
                audit = runpy.run_path(str(Path(__file__).with_name("audit-shot-field-formats.py")))
                parsed = audit["isolated"](x["raw"], reference)
            times[mode] = times.get(mode, 0) + x["seconds"]
            for j, i in enumerate(reference):
                k = str(i)
                assert (
                    mode not in rows[k]
                    and s["sha"](root / f"{mode}-{k}.png") == frames[k]["images"][mode]
                )
                rows[k][mode] = (
                    parsed[j]
                    if parsed and parsed[j]
                    else {"combo": None, "damage": None, "invalid": True}
                )
    assert all(set(x) == set(modes) for x in rows.values())
    return frames, rows, dict(identity=model, receipts=receipts, seconds=times)


def score(frames, rows, modes=MODES):
    def count(ids, mode, fields):
        correct = []
        wrong = []
        blank = []
        invalid = []
        for i in ids:
            x = rows[i][mode]
            if x.get("invalid"):
                invalid.append(i)
            elif any(x[f] is None for f in fields):
                blank.append(i)
            elif all(x[f] == frames[i][f] for f in fields):
                correct.append(i)
            else:
                wrong.append(i)
        return dict(
            correct=correct,
            wrong=wrong,
            blank=blank,
            invalid=invalid,
            distinct=len({tuple(frames[i][f] for f in fields) for i in correct}),
        )

    paired = {"crop", "large"} <= set(modes)
    for row in rows.values() if paired else ():
        row["paired"] = {
            k: row["crop"][k] if row["crop"][k] == row["large"][k] else None
            for k in ("combo", "damage")
        }
        if any(row[k].get("invalid") for k in ("crop", "large")):
            row["paired"]["invalid"] = True
    outcomes = {}
    for mode in modes + (("paired",) if paired else ()):
        g = outcomes[mode] = {}
        for cols in (["combo"], ["damage"], ["combo", "damage"]):
            eligible = [k for k, x in frames.items() if all(x[f] is not None for f in cols)]
            if not eligible:
                continue
            stats = g["+".join(cols)] = count(eligible, mode, cols)
            print(
                mode,
                cols,
                len(stats["correct"]),
                len(stats["wrong"]),
                len(stats["blank"]),
                len(stats["invalid"]),
                stats["distinct"],
            )
        g["falsePositive"] = [
            k
            for k, x in frames.items()
            if x["absent"] and any(rows[k][mode][f] is not None for f in ("combo", "damage"))
        ]
        g["invalid"] = [k for k, x in rows.items() if x[mode].get("invalid")]
        g["trueNegative"] = [
            k
            for k, x in frames.items()
            if x["absent"] and k not in g["invalid"] and k not in g["falsePositive"]
        ]
        print(
            "false",
            g["falsePositive"],
            "invalid",
            len(g["invalid"]),
            "true negatives",
            len(g["trueNegative"]),
        )
    return outcomes


def report(root, size, batch):
    frames, rows, meta = collect(root, size, batch)
    results = score(frames, rows)
    out = Path(mkdtemp(dir=root, prefix="report-"))
    s["s"]["lib"]["save"](
        out / "scores.json",
        dict(
            schemaVersion=1,
            inputs=s["sha"](root / "inputs.json"),
            rows=rows,
            references={
                k: {f: v[f] for f in ("combo", "damage", "absent")} for k, v in frames.items()
            },
            results=results,
            **meta,
        ),
    )
    print(out)

    def pair(x):
        if x.get("invalid"):
            return "整批无效"
        return escape(
            " / ".join(str(x[k]) if x[k] is not None else "—" for k in ("combo", "damage"))
        )

    html = [
        '<meta charset="utf-8"><title>连击和累计伤害逐帧复查</title><style>body{max-width:1160px;margin:auto;background:#101826;color:white;font:16px system-ui}article{border-top:1px solid #334459;padding:16px;display:flex;align-items:center;flex-wrap:wrap;gap:18px}header{position:sticky;top:0;padding:15px;background:#203044}b{color:#ffc495}button{font:inherit;background:#b9eddf;border:0;padding:9px}</style><h1>本机识图对照 · '
        + escape(size)
        + "</h1><header>每项依次为连击 / 累计伤害。横线表示无读数或没有参考。点击图片查看原尺寸。 <button onclick=\"document.querySelectorAll('article[data-pass]').forEach(x=>x.hidden=!x.hidden);document.querySelectorAll('article[data-pass]').forEach(x=>x.style.display=x.hidden?'none':'flex')\">切换是否只看错误和漏读</button></header>"
    ]
    for k in sorted(rows, key=int):
        r = rows[k]
        x = frames[k]

        def failed(mode, x=x, r=r):
            return r[mode].get("invalid") or any(
                (x["absent"] or x[f] is not None) and x[f] != r[mode][f]
                for f in ("combo", "damage")
            )

        summary = "".join(
            f"<div>{name}　"
            + ("<b>" + pair(r[mode]) + "</b>" if failed(mode) else pair(r[mode]))
            + "</div>"
            for name, mode in zip(
                ("全图", "原裁区", "放大", "两裁区一致"), (*MODES, "paired"), strict=True
            )
        )
        flag = "" if any(failed(mode) for mode in MODES) else " data-pass"
        html.append(
            f'<article{flag}><a href="../full-{k}.png"><img width="320" src="../full-{k}.png"></a><a href="../large-{k}.png"><img width="330" src="../crop-{k}.png"></a><div>#{k} · 参考 {pair(x)}{" · 无目标栏" if x["absent"] else ""}{summary}</div></article>'
        )
    (out / "index.html").write_text("".join(html), encoding="utf8")


if __name__ == "__main__":
    report(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
