"""Replay OCR and local model evidence through Studio. Keep uncertain outputs in the candidate pool."""

import runpy
import sys
import threading
from bisect import bisect_right
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

from gamingcreator.ui.server import create_server

studio = runpy.run_path(str(Path(__file__).with_name("replay-shot-damage-studio.py")))
s = studio["s"]


def extend(root, policy, source, images, values, times, rows):
    inputs = s["read"](root / "inputs.json")
    for k, record in rows.items():
        result = record[policy]
        if result.get("invalid") or result["damage"] is None:
            continue
        assert k not in values
        img = root / f"large-{k}.png"
        assert s["sha"](img) == inputs["frames"][k]["images"]["large"]
        images[k] = img
        values[k] = result["damage"]
        i = int(k)
        source["view"]["evidence"].append(dict(id=k, kind="image", startUs=times[i]))
        source["view"]["timeline"].append(
            dict(eventId="n" + k, startUs=times[i], endUs=times[i + 1], evidenceIds=[k])
        )


def annotate(row, times, truth):
    k = row["hit"]
    if k is None:
        row.update(status="missing")
        return
    t = row["clip"]
    start, end = t["startUs"], t["endUs"]
    assert start <= times[int(k)] < end
    v = row["value"]
    status = "uncertain" if k not in truth else ("correct" if truth[k] == v else "wrong")
    support = sum(
        max(0, min(end, times[int(i) + 1]) - max(start, times[int(i)]))
        for i, value in truth.items()
        if value == v
    )
    mid = bisect_right(times, (start + end) // 2) - 1
    row.update(status=status, supportUs=support, midFrame=mid, midExact=truth.get(str(mid)) == v)


def run(cascade, margin, reference, url):
    root = cascade.parent.parent
    a = s["read"](cascade / "cascade.json")
    b = s["read"](margin / "margin.json")
    assert b["cascade"] == s["sha"](cascade / "cascade.json")
    assert a["reference"] == s["sha"](reference / "bind.json")
    assert a["inputs"] == s["sha"](cascade.parent / "inputs.json")
    assert b["inputs"] == s["sha"](margin.parent / "inputs.json")
    assert b["policy"] == "isolated"
    refs = s["read"](reference / "bind.json")["references"]
    truth = {k: v for group in refs.values() for k, v in group.items() if int(k) > 326}
    primary = set(truth.values())
    truth.update(b["extra"])
    questions = {
        "original": primary,
        "extra": set(b["extra"].values()),
        "wrong": {3213, 3218, 3489},
        "uncertain": {4107, 7390, 7981, 8295, 962},
    }
    assert not (questions["wrong"] | questions["uncertain"]) & set(truth.values())
    cases = [
        dict(text=f"累计伤害达到{v:,}点", keyword="", kind=kind, value=v)
        for kind, vs in questions.items()
        for v in sorted(vs)
    ]
    out = Path(mkdtemp(dir=root, prefix="cascade-studio-"))
    print(out, flush=True)
    result = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        for policy in ("ocr", "large", "paired"):
            source, images, values = studio["inputs"](root)
            times = s["read"](root.parent.parents[3] / (source["run"]["sourceSha256"] + ".json"))[
                "times"
            ]
            if policy != "ocr":
                for folder, rows in [
                    (cascade.parent, a["results"]["digits"]["rows"]),
                    (margin.parent, b["rows"]),
                ]:
                    extend(folder, policy, source, images, values, times, rows)
            source["view"]["timeline"].sort(key=lambda e: e["startUs"])
            for event in source["view"]["timeline"]:
                event["observableFacts"] = [
                    "累计伤害 DAMAGE " + str(values[event["evidenceIds"][0]])
                ]

            def serve(route, request, images=images):
                k = parse_qs(urlsplit(request.url).query)["id"][0]
                route.fulfill(path=images[k], content_type="image/png")

            page = browser.new_page()
            page.route("**/api/evidence?*", serve)
            page.goto(url + "/studio")
            rows = page.evaluate(studio["JS"], dict(source=source, cases=cases, damageStudy=True))
            page.close()
            for row in rows:
                annotate(row, times, truth)
            result[policy] = dict(rows=rows, values=values)
            for kind in questions:
                part = [r for r in rows if r["kind"] == kind]
                hits = [r for r in part if r["status"] == "correct"]
                print(
                    policy,
                    kind,
                    len(part),
                    len(hits),
                    sum(r.get("midExact", False) for r in hits),
                    sum(r["supportUs"] >= 100000 for r in hits),
                    [(r["value"], r["hit"]) for r in part if r["status"] in ("wrong", "uncertain")],
                )
        browser.close()
    s["s"]["lib"]["save"](
        out / "replay.json",
        dict(schemaVersion=1, margin=s["sha"](margin / "margin.json"), result=result),
    )


if __name__ == "__main__":
    server = create_server("127.0.0.1", 0, Path.cwd())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        run(*map(Path, sys.argv[1:]), url=f"http://127.0.0.1:{server.server_port}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
