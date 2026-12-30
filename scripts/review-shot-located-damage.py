"""Show sparse and locally expanded detections including rejected and off-screen reads."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

m = runpy.run_path(str(Path(__file__).with_name("read-shot-located-damage.py")))
s = m["s"]


def run(root):
    search = root.parent
    loc = s["read"](search / "search.json")
    numbers = s["read"](root / "numbers.json")
    assert numbers["parent"] == s["sha"](search / "search.json")
    assert loc["parent"] == s["sha"](search.parent / "bind.json")
    data = s["read"](search.parent / "bind.json")
    src = s["read"](search.parents[3] / (loc["source"] + ".json"))
    base = set(src["base"])
    refs = {i: v for g in data["references"].values() for i, v in g.items() if int(i) > 326}
    print("references", len(refs), len(set(refs.values())))
    out = Path(mkdtemp(dir=root, prefix="review-"))
    html = [
        '<meta charset="utf-8"><title>从整帧定位累计伤害</title><style>body{margin:auto;max-width:1000px;font:16px system-ui;color:#fff;background:#142032}article{border-top:1px solid #405575;padding:14px;display:flex;gap:25px;align-items:center}header{position:sticky;top:0;background:#283d54;padding:14px}strong{color:#9cebc5}</style><h1>从整帧定位累计伤害</h1><header>左图为定位结果。按原帧顺序列出分数达到 0.50 的候选及遗漏参考。首段只用于学习行名。数值是累计伤害，不能当作单次暴击。</header>'
    ]
    summary = {}
    for t in [0.5, 0.6]:
        anchors = [x["us"] for x in loc["records"].values() if x["us"] in base and x["score"] >= t]
        for radius in [0, 500000, None]:
            frames = [
                i
                for i, x in loc["records"].items()
                if radius is None
                or x["us"] in base
                or any(abs(x["us"] - u) <= radius for u in anchors)
            ]
            picks = [i for i in frames if loc["records"][i]["score"] >= t]
            roi = [i for i in picks if i in numbers["records"]]
            values = {
                i: numbers["records"][i]["value"]
                for i in roi
                if numbers["records"][i]["value"] is not None
            }
            good = [i for i, x in values.items() if refs.get(i) == x]
            k = f"{t}-{radius}"
            summary[k] = dict(
                frames=len(frames),
                picks=len(picks),
                roi=len(roi),
                correct=len(good),
                distinct=len({refs[i] for i in good}),
                outside=[i for i in values if i not in refs],
                wrong=[i for i in values if i in refs and i not in good],
            )
            print(k, summary[k])
    for i in sorted(loc["records"], key=int):
        x = loc["records"][i]
        if x["score"] < 0.5 and i not in refs:
            continue
        r = numbers["records"].get(i)
        img = "未达到定位门槛" if x["score"] < 0.5 else "数字区超出画面"
        if r:
            assert r["sha"] == s["sha"](root / f"roi-{i}.png")
            img = f'<img width="392" src="../roi-{i}.png">'
        html.append(
            f"<article>{img}<div>第 {i} 帧 · {x['us'] / 1e6:.3f} 秒 · {'固定' if x['us'] in base else '其他'} · {x['score']:.3f}<p>目读 {refs.get(i, '无参考')}　<strong>读数 {(r or {}).get('value') or '—'}</strong></p></div></article>"
        )
    (out / "index.html").write_text("".join(html), encoding="utf8")
    s["s"]["lib"]["save"](
        out / "summary.json",
        dict(schemaVersion=1, parent=s["sha"](root / "numbers.json"), summary=summary),
    )
    print(out)


if __name__ == "__main__":
    run(Path(sys.argv[1]))
