"""Use repeated ordinary rows to get later occurrences. Reuse verified cut exports and OCR."""

import asyncio
import runpy
import sys
import threading
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

from gamingcreator.ui.server import create_server

v = runpy.run_path(str(Path(__file__).with_name("render-shot-award-studio.py")))
r = v["r"]
read, sha = v["read"], v["sha"]
JS = """async ({source,requests})=>{
 const {findAll}=await import('/assets/studio/script-first.js');
 const signal=new AbortController().signal,results=[];
 for(const text of requests){
  const timeline=source.view.timeline.filter(e=>e.observableFacts[0]===text);
  const local={...source,view:{...source.view,timeline}};
  for(const frames of [30,60]){
   const input=Array.from({length:timeline.length+1},()=>({text,frames,keyword:''}));
   const trace=[];
   const chosen=await findAll('pickup-study',[local],input,signal,trace);
   if(chosen.at(-1).choice!==null||trace.at(-1).outcome!=='overlap')throw Error('expected exhaustion');
   for(const row of chosen.slice(0,-1)){
    const {eventId:hit,clip}=row.choice;
    results.push({frames,text,hit,clip});
   }
  }
 }
 return results
}"""


def replay(root, d, script=JS, requests=None):
    files = {k: root / (k + ".png") for k in d["frames"]}
    assert all(sha(p) == d["frames"][k] for k, p in files.items())
    server = create_server("127.0.0.1", 0, Path.cwd())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="msedge")
            page = b.new_page()
            page.route(
                "**/api/evidence?*",
                lambda h: h.fulfill(
                    path=files[parse_qs(urlsplit(h.request.url).query)["id"][0]],
                    content_type="image/png",
                ),
            )
            page.goto(f"http://127.0.0.1:{server.server_port}/studio")
            if requests is None:
                requests = list(
                    dict.fromkeys(t["text"] for t in d["results"] if t["kind"] == "match")
                )
            result = page.evaluate(script, dict(source=d["source"], requests=requests))
            b.close()
            return result
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


async def main(previous, receipt):
    loc = receipt.parent
    study = read(previous.parent / "study.json")
    base = read(previous / "cuts.json")
    assert base["input"] == sha(previous.parent / "study.json")
    old = read(receipt / "readback.json")
    assert old["locations"] == sha(loc / "locations.json")
    results = await asyncio.to_thread(replay, previous.parent, study)
    assert len({(x["hit"], x["frames"]) for x in results}) == len(results) == 10
    source = read(loc / "locations.json")
    mf, meta = r["hud"]["evidence"](loc.parent)
    src = Path(meta["media"]["sourcePath"])
    assert sha(src) == source["source"] == study["source"]["run"]["sourceSha256"]
    i, x, y = source["seed"]
    template = mf.parent / meta["images"][i]["path"]
    assert sha(template) == meta["images"][i]["sha256"]
    patch = r["hud"]["template"](r["hud"]["gray"](template), x, y)
    out = Path(mkdtemp(dir=previous, prefix="later-"))
    print(out, flush=True)
    cuts = {}
    inputs = {}
    for row in results:
        key = row["hit"] + "-" + str(row["frames"])
        if key in base["cuts"]:
            before = base["cuts"][key]
            assert (
                before["clip"] == row["clip"]
                and sha(previous / (key + ".mp4")) == before["sha"] == old["inputs"][key]
            )
            cuts[key] = dict(**before, reused=True)
            continue
        path = out / (key + ".mp4")
        await v["render"](path, src, row)
        cuts[key] = dict(clip=row["clip"], frames=row["frames"], sha=sha(path), reused=False)
        inputs[key] = (path, {i: (0, i) for i in range(row["frames"])})
    r["lib"]["save"](
        out / "later.json",
        dict(
            schemaVersion=1,
            input=sha(previous / "cuts.json"),
            readback=sha(receipt / "readback.json"),
            cuts=cuts,
        ),
    )
    await r["measure"](loc, patch, inputs)


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
