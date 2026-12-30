"""Audit exact agreement on visible four-digit totals, split by time, not by frames."""

import runpy
import sys
from html import escape
from pathlib import Path
from tempfile import mkdtemp

b = runpy.run_path(str(Path(__file__).with_name("read-shot-burst.py")))
s = b["s"]


def regions():
    return {
        "前段": dict(enumerate(b["d"]["DAMAGE"], 302)),
        "后段": {
            **dict(
                enumerate(
                    [
                        1092,
                        1232,
                        1324,
                        1375,
                        1398,
                        1404,
                        1404,
                        1699,
                        1899,
                        2019,
                        2474,
                        2652,
                        2751,
                        2796,
                        2808,
                        2969,
                        3215,
                        3371,
                        3459,
                        3499,
                    ],
                    373,
                )
            ),
            **dict.fromkeys(range(393, 414), 3510),
            **dict.fromkeys(range(415, 418), 3510),
            419: 4500,
            420: 4739,
            421: 4862,
            **dict.fromkeys(range(422, 446), 4914),
            449: 8409,
            **dict.fromkeys(range(450, 454), 8425),
            **dict(
                enumerate(
                    [
                        2149,
                        2946,
                        3425,
                        3425,
                        4752,
                        5649,
                        5957,
                        7409,
                        8375,
                        8966,
                        9153,
                        9438,
                        9438,
                        9620,
                        9723,
                        9769,
                    ],
                    575,
                )
            ),
            **dict.fromkeys(range(591, 600), 9782),
        },
    }


def run(root):
    source = s["read"](root / "burst.json")
    assert source["source"] == b["KEY"]
    out = Path(mkdtemp(dir=root, prefix="audit-"))
    html = [
        '<meta charset="utf-8"><title>逐帧复查累计伤害</title><style>body{max-width:1080px;margin:auto;background:#151b25;color:white;font:17px system-ui}article{display:flex;gap:16px;margin:12px}strong{color:#ff927d}header{position:sticky;top:0;background:#34415a;padding:12px}</style><h1>逐帧复查累计伤害</h1><header>左边是原片，右边是四种处理的 OCR。至少两种读数一致且其余没有四位数冲突时才保留。开发校准，未独立人评。</header>'
    ]
    groups = {}
    for name, labels in regions().items():
        rows = groups[name] = []
        for i, target in labels.items():
            x = source["records"][str(i)]
            assert s["sha"](root / f"{i}.png") == x["sha"]
            values = [v["value"] for v in x["data"].values() if v["value"] is not None]
            assert x["value"] == b["choose"](values)
            strict = x["value"] if len(values) >= 2 else None
            rows.append(
                dict(frame=i, target=target, base=x["base"], loose=x["value"], strict=strict)
            )
            txt = "　".join(escape(v["text"] or "—") for v in x["data"].values())
            flag = (
                f"<strong>单次误读 {x['value']}</strong>"
                if x["value"] not in (None, target)
                else ""
            )
            html.append(
                f'<article><img src="../{i}.png"><div>{name} #{i} · {x["us"] / 1e6:.3f} 秒 · 目读 {target} {flag}<p>反相、增强、白字、放大　{txt}</p>保留 {strict or "—"}</div></article>'
            )
        for mode in ["loose", "strict"]:
            good = [x for x in rows if x[mode] == x["target"]]
            print(
                name,
                mode,
                len(rows),
                len(good),
                [x["frame"] for x in rows if x[mode] not in (None, x["target"])],
                len({x["target"] for x in good}),
                len(set(labels.values())),
            )
    print(out)
    s["s"]["lib"]["save"](
        out / "audit.json",
        dict(schemaVersion=1, parent=s["sha"](root / "burst.json"), groups=groups),
    )
    (out / "index.html").write_text("".join(html), encoding="utf8")


if __name__ == "__main__":
    run(Path(sys.argv[1]))
