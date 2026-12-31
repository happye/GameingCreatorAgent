"""Replay Studio's actual three-frame duplicate check on local variants with known edit differences."""

import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import urlsplit

import av
from playwright.sync_api import sync_playwright

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))
w = runpy.run_path(str(Path(__file__).with_name("retime-shot-fish.py")))
STATIC = Path("src/gamingcreator/ui/static")
JS = """async (rows)=>{
 const {checkFrames}=await import('/studio/shot-review.js')
 const signal=new AbortController().signal,cache=new Map()
 const issues=await checkFrames(rows,signal,cache)
 const pairs=[]
 for (let i=0;i<rows.length;i++){
   const self=await checkFrames([rows[i],rows[i]],signal,cache)
   if(!self[1].includes("近似"))throw Error("duplicate missed")
   for(let j=i+1;j<rows.length;j++){
     const [,issue]=await checkFrames([rows[i],rows[j]],signal,cache)
     pairs.push([i,j,issue])
   }
 }
 return {issues,pairs,samples:Array.from(cache.values()).map(sample=>sample.map(p=>Array.from(p)))}
}"""


def compare(roots, count=157):
    files = {}
    sources = {}
    for root in roots:
        path = root / (
            "inset.json"
            if count == 270
            else "trial.json"
            if (root / "trial.json").exists()
            else "sync.json"
        )
        doc = w["checked"](path) if path.name == "sync.json" else s["read"](path)
        sources[root.name] = s["sha"](path)
        entries = (
            [dict(name="inset.mp4", frames=270, sha=doc["sha"])] if count == 270 else doc["files"]
        )
        for file in entries:
            if file["frames"] != count:
                continue
            p = root / file["name"]
            assert s["sha"](p) == file["sha"]
            with av.open(str(p)) as media:
                stream = media.streams.video[0]
                assert (
                    stream.start_time == 0 and stream.frames == count and stream.average_rate == 30
                )
            name = root.name + ".mp4" if count == 270 else p.name
            assert name not in files
            files[name] = p
    assets = {
        "/source-clock.js": STATIC / "source-clock.js",
        "/studio/shot-review.js": STATIC / "studio/shot-review.js",
    }
    rows = []
    for name, p in files.items():
        duration = round(count * 1e6 / 30)
        rows.append(
            dict(
                url="/" + name,
                choice=dict(clip=dict(startUs=0, endUs=duration, sourceSha256=s["sha"](p))),
                sourceClock=dict(
                    durationUs=duration, originUs=0, videoStartUs=0, videoEndUs=duration
                ),
            )
        )

    def handler(route):
        path = urlsplit(route.request.url).path
        if path == "/":
            route.fulfill(content_type="text/html", body='<script src="/source-clock.js"></script>')
        elif path in assets:
            route.fulfill(content_type="text/javascript", path=assets[path])
        elif path[1:] in files:
            content = files[path[1:]].read_bytes()
            start = int(route.request.headers.get("range", "bytes=0-").split("=")[1].split("-")[0])
            route.fulfill(
                status=206,
                content_type="video/mp4",
                headers={
                    "Accept-Ranges": "bytes",
                    "Content-Range": f"bytes {start}-{len(content) - 1}/{len(content)}",
                },
                body=content[start:],
            )
        else:
            route.abort()

    with sync_playwright() as pw:
        b = pw.chromium.launch(channel="msedge")
        page = b.new_page()
        page.route("**/*", handler)
        page.goto("http://studio.local/")
        result = page.evaluate(JS, rows)
        b.close()
    assert len(result["samples"]) == len(files)
    n = list(files)
    print(n)
    for i, j, issue in result["pairs"]:
        if issue:
            print(n[i], n[j], issue)
    out = Path(mkdtemp(dir=roots[0], prefix="browser-"))
    s["s"]["lib"]["save"](
        out / "browser.json",
        dict(
            schemaVersion=1,
            sources=sources,
            code={k: s["sha"](v) for k, v in assets.items()},
            rows=rows,
            result=result,
        ),
    )
    print(out)


if __name__ == "__main__":
    if sys.argv[1].isdigit():
        compare(list(map(Path, sys.argv[2:])), int(sys.argv[1]))
    else:
        compare(list(map(Path, sys.argv[1:])))
