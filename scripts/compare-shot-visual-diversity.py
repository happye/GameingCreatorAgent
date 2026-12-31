"""Compare visual overlap in retrieved events and actual cut proposals. Leave ranks auditable."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

s = runpy.run_path(str(Path(__file__).with_name("check-shot-repeat.py")))
read, sha = s["read"], s["sha"]


def shared(a, b):
    if a[0] != b[0]:
        return 0
    return max(0, min(a[2], b[2]) - max(a[1], b[1]))


def union(spans):
    total = 0
    end = {}
    for key, start, stop in sorted(spans):
        total += max(0, stop - max(start, end.get(key, 0)))
        end[key] = max(stop, end.get(key, 0))
    return total


def order(spans, fraction):
    kept = []
    later = []
    for i, t in enumerate(spans):
        if any(
            shared(t, spans[j]) * 100 >= fraction * min(t[2] - t[1], spans[j][2] - spans[j][1])
            for j in kept
        ):
            later.append(i)
        else:
            kept.append(i)
    return kept + later, len(later)


def view(spans, offsets):
    return [("visual", a + offsets[k], b + offsets[k]) for k, a, b in spans]


def score(spans, offsets, checks):
    vis = view(spans, offsets)
    out = {}
    for name, axis, level in [
        ("base", None, 0),
        ("file80", spans, 80),
        ("visual80", vis, 80),
        ("visual50", vis, 50),
        ("visual90", vis, 90),
    ]:
        indices, count = order(axis, level) if axis is not None else (list(range(len(vis))), 0)
        head = indices[:3]
        assert sorted(indices) == list(range(len(vis)))
        out[name] = dict(
            order=indices,
            deferred=count,
            unique=union([vis[i] for i in head]),
            clear=any(not checks[i]["missing"] and not checks[i]["hold"] for i in head),
            words=sorted({word for i in head for word in checks[i]["overlap"]}),
        )
    return out


def main(axis, screen):
    offsets = read(axis / "visual.json")["offsets"]
    guard = s["alloc"]["verified"]("s01-guard")
    pool = s["alloc"]["verified"]("s01-pool")
    inputs = s["alloc"]["verified"]("r03")
    assert (
        pool["input"]
        == sha(screen.parent.parent / "s01-guard.json")
        == read(screen / "screen.json")["input"]
    )
    assert guard["input"] == sha(screen.parent.parent / "r03.json")
    plans = read(screen.parent / "drafts.json")["games"]["atom"]["lines"]
    rows = []
    for row, g in zip(inputs["rows"], guard["rows"], strict=True):
        if row["game"] != "atom":
            continue
        checks = g["checks"]
        events = row["plans"]["base"]
        assert g["query"] == row["query"] and events == [
            [t["source"], t["start"], t["end"]] for t in checks
        ]
        item = dict(
            query=row["query"],
            mode=row["mode"],
            kind=row["kind"],
            event=score(events, offsets, checks),
            n=len(events),
        )
        if row["kind"] == "draft":
            (i,) = [j for j, r in enumerate(plans) if r["text"] == row["query"]]
            hits = pool["results"]["atom-" + row["mode"]]["pool"][i]
            spans = [
                (h["clip"]["sourceSha256"], h["clip"]["startUs"], h["clip"]["endUs"]) for h in hits
            ]
            selected = [checks[h["rank"] - 1] for h in hits]
            assert all(c["source"] == a[0] for c, a in zip(selected, spans, strict=True))
            item.update(
                index=i + 1, cut=score(spans, offsets, selected), ranks=[h["rank"] for h in hits]
            )
        rows.append(item)
    for stage in ("event", "cut"):
        for mode in ("semantic", "hybrid"):
            group = [r for r in rows if r["mode"] == mode and r["kind"] == "draft"]
            print(stage, mode, len(group), sum(len(r[stage]["base"]["order"]) for r in group))
            for key in group[0][stage]:
                values = [r[stage][key] for r in group]
                bases = [r[stage]["base"] for r in group]
                print(
                    key,
                    sum(t["deferred"] for t in values),
                    sum(
                        t["order"][:3] != b["order"][:3] for t, b in zip(values, bases, strict=True)
                    ),
                    round(sum(t["unique"] for t in values) / 1e6, 2),
                    sum(t["clear"] for t in values),
                    sum(
                        bool(set(b["words"]) - set(t["words"]))
                        for t, b in zip(values, bases, strict=True)
                    ),
                )
    out = Path(mkdtemp(dir=screen, prefix="diverse-"))
    s["lib"]["save"](
        out / "diversity.json",
        dict(
            schemaVersion=1,
            axis=sha(axis / "visual.json"),
            screen=sha(screen / "screen.json"),
            pool=sha(screen.parent.parent / "s01-pool.json"),
            rows=rows,
        ),
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
