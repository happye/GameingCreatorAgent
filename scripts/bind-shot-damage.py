"""V03. Source-time and cut-limited binding of exact DAMAGE labels to numeric readings."""

import runpy
import sys
from bisect import bisect_right
from pathlib import Path
from tempfile import mkdtemp

a = runpy.run_path(str(Path(__file__).with_name("audit-shot-burst.py")))
s = a["s"]


def bind(records, edges, window):
    known = {}
    chosen = {}
    last = prev = None
    for i in sorted(records):
        x = records[i]
        t = x["us"]
        group = bisect_right(edges, t)
        if last is None or i != last + 1 or group != prev:
            first = i
        if x["label"] == "DAMAGE":
            known.setdefault(first, []).append(i)
        if x["strict"] is not None:
            chosen[i] = first
        last = i
        prev = group
    return {
        i: min(near, key=lambda j: abs(records[i]["us"] - records[j]["us"]))
        for i, first in chosen.items()
        if (
            near := [
                j
                for j in known.get(first, [])
                if abs(records[i]["us"] - records[j]["us"]) <= window
            ]
        )
    }


def run(root):
    data = s["read"](root / "fields.json")
    assert data["parent"] == s["sha"](root.parent / "burst.json")
    src = s["read"](root.parent.parent / (a["b"]["KEY"] + ".json"))
    r = {int(i): x for i, x in data["records"].items()}
    groups = a["regions"]()
    groups["三位数"] = {
        **dict(enumerate([364, 456, 456, 518, 555, 606, 683, 732, 748, 842, 904, 942], 540)),
        553: 969,
        **dict.fromkeys(range(554, 575), 970),
    }
    absent = {
        i
        for i, x in r.items()
        if x["base"] and not (302 <= i <= 326 or 373 <= i <= 453 or 540 <= i <= 599)
    }
    assert len(absent) == 101
    out = Path(mkdtemp(dir=root, prefix="bind-"))
    plans = {"number": {i: None for i, x in r.items() if x["strict"] is not None}}
    for ms in (0, 100, 250, 500, 1000):
        plans[str(ms)] = bind(r, src["edges"], ms * 1000)
    for mode, plan in plans.items():
        print(mode, "absent", len(absent & plan.keys()))
        for name, refs in groups.items():
            ids = plan.keys() & refs.keys()
            ok = [i for i in ids if r[i]["strict"] == refs[i]]
            print(
                name,
                len(ok),
                len(ids) - len(ok),
                len(refs),
                len({refs[i] for i in ok}),
                len(set(refs.values())),
            )
    print(
        "outside",
        [
            (i, r[i]["strict"])
            for i in plans["number"]
            if not any(i in refs for refs in groups.values())
        ],
    )
    s["s"]["lib"]["save"](
        out / "bind.json",
        dict(
            schemaVersion=1,
            parent=s["sha"](root / "fields.json"),
            references=groups,
            absent=sorted(absent),
            plans=plans,
        ),
    )
    page = [
        '<meta charset="utf-8"><title>伤害数字与行名</title><style>body{max-width:1100px;margin:auto;font:16px system-ui;color:white;background:#161f2c}article{display:flex;gap:16px;padding:8px}header{position:sticky;top:0;padding:15px;background:#254263}</style><h1>伤害数字与行名</h1><header>左图是数字所在帧，右图是最近的 DAMAGE 行名。限同一连续画面前后 1 秒。仅作开发对照。</header>'
    ]
    for name, refs in groups.items():
        for i, target in refs.items():
            x = r[i]
            prefix = "../" if x["extra"] else "../../"
            assert s["sha"](out / prefix / f"{i}.png") == x["sha"]
            j = plans["1000"].get(i)
            right = ""
            if j is not None:
                assert s["sha"](root / f"label-{j}.png") == r[j]["labelSha"]
                right = f'<img src="../label-{j}.png">第 {j} 帧　{(r[j]["us"] - x["us"]) / 1000:+.0f} 毫秒'
            page.append(
                f'<article><img src="{prefix}{i}.png"><div>{name} #{i}<p>目读 {target}</p>保留 {x["strict"] if j is not None else "—"}</div>{right}</article>'
            )
    (out / "index.html").write_text("".join(page), encoding="utf8")
    print(out)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
