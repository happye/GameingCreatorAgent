"""Measure partial source reuse and Studio thumbnail hints on actual draft cuts."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import urlsplit

from playwright.sync_api import sync_playwright

v = runpy.run_path(str(Path(__file__).with_name("check-shot-browser-variants.py")))
r = v["s"]["s"]
read, sha = r["read"], r["sha"]
assets = {f"/{name}": v["STATIC"] / name for name in ("source-clock.js", "studio/shot-review.js")}


def route_local(route, files):
    path = urlsplit(route.request.url).path
    if path == "/":
        route.fulfill(content_type="text/html", body='<script src="/source-clock.js"></script>')
    elif path in assets:
        route.fulfill(content_type="text/javascript", path=assets[path])
    elif path in files:
        p = files[path]
        size = p.stat().st_size
        start = int(route.request.headers.get("range", "bytes=0-").split("=")[1].split("-")[0])
        with p.open("rb") as f:
            f.seek(start)
            body = f.read(2**21)
        route.fulfill(
            status=206,
            content_type="video/mp4",
            headers={
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes {start}-{start + len(body) - 1}/{size}",
            },
            body=body,
        )
    else:
        route.abort()


def trace(page, root, game, plan, files):
    meta = read(root / f"{game}.json")
    assert meta["video"] == sha(root / f"{game}.mp4") and meta["input"] == sha(root / "drafts.json")
    rows = []
    ids = []
    for i, line in enumerate(plan["lines"], 1):
        if not (item := line["B"]["pick"]):
            continue
        c = item["clip"]
        src = plan["sources"][c["runId"]]
        url = "/" + c["sourceSha256"] + ".mp4"
        if url not in files:
            path = Path(src["sourcePath"])
            assert sha(path) == c["sourceSha256"] == src["sha256"]
            files[url] = path
        assert src["originSeconds"]["numerator"] == 0
        rows.append(
            dict(
                url=url,
                choice=dict(clip=c),
                sourceClock=dict(originUs=0, durationUs=src["durationUs"]),
            )
        )
        ids.append(i)
    browser = page.evaluate(v["JS"], rows)
    hints = [(ids[i], ids[j]) for i, j, msg in browser["pairs"] if "近似" in msg]
    stats = r["stats"](plan["lines"])
    spans = stats["pairs"]
    for a in spans:
        a["hint"] = (a["prev"], a["now"]) in hints
    long = [a for a in spans if a["end"] - a["start"] >= 1000000]
    print(
        game,
        len(rows),
        [round(stats["totals"][key] / 1e6, 3) for key in ("all", "adjacent", "10")],
        len(hints),
        len(long),
        sum(x["hint"] for x in long),
        max((round((a["end"] - a["start"]) / 1e6, 3), a["prev"], a["now"]) for a in spans),
        flush=True,
    )
    return dict(
        input=meta["input"], video=meta["video"], ids=ids, browser=browser, hints=hints, **stats
    )


def main(base, retimed, guarded):
    out = Path(mkdtemp(dir=guarded, prefix="partial-"))
    print(out, flush=True)
    files = {}
    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="msedge")
        page = b.new_page()
        page.route("**/*", lambda route: route_local(route, files))
        page.goto("http://studio.local/")
        for arm, paths in [("original", [base]), ("revised", [retimed, guarded])]:
            plans = {
                game: (folder, plan)
                for folder in paths
                for game, plan in read(folder / "drafts.json")["games"].items()
            }
            for game, (folder, plan) in plans.items():
                report = trace(page, folder, game, plan, files)
                r["lib"]["save"](
                    out / f"{arm}-{game}.json",
                    dict(schemaVersion=1, assets={k: sha(p) for k, p in assets.items()}, **report),
                )
        b.close()


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
