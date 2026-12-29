"""S01. Replay fixed ranked intervals through Studio's real clip and frame checks."""

import hashlib
import json
import threading
from pathlib import Path

import httpx
from playwright.sync_api import sync_playwright

from gamingcreator.ui.server import create_server

W = Path(".cache/scratch/shot95")
OBS = W.parent / "observations"
PROJECTS = {
    "town": "artifacts/心动小镇-下班以后-1217",
    "atom": "artifacts/demo-phase0",
    "nikki": "artifacts/test04",
}
JS = r"""async ({project,runs,rows})=>{
 const api=await import('/assets/studio/api.js');
 const {candidates,verifyFrame}=await import('/assets/studio/crosscut.js');
 const signal=new AbortController().signal, sources=[],verified=new Set();
 for(const run of runs){
    const view=await api.inspect(project,run.id,signal);
    if(!run.completedEligible||!run.sourceClock||!api.matchesInspection(view,project,run))throw Error('source changed');
    sources.push({view,run});
 }
 const prepared=[];
 for(const row of rows){
   const options=[];
   for(const [i,c] of row.checks.entries()){
     const {view,run}=sources.find(s=>s.run.sourceSha256===c.source);
     const events=view.timeline.filter(e=>e.startUs===c.start&&e.endUs===c.end);
     if(events.length!==1){options.push(null);continue}
     const e=events[0],fact=(e.displayFacts||e.observableFacts||[]).flatMap(line=>line.split(/[，,；;。！？!?\n]|但是?|然而|不过|随后|接着|而后|却/)).find(part=>part.trim().length>1);
     if(!fact){options.push(null);continue}
     // The selected event already came from retrieval. Pass its own fact as
     // the lookup key; do not count this as evidence that it fits the script.
     const hit=candidates(project,run,{...view,timeline:events},fact,Math.ceil(row.frames*1e6/30),null,'').next().value;
     options.push(hit?{...hit,rank:i+1}:null);
   }
   prepared.push(options);
 }
 const trials={};
 for(const arm of ['first','pick','guarded']){
   const results=[];
   for(const [j,row] of rows.entries()){
     const options=prepared[j].filter(Boolean),rank=arm==='first'?1:row[arm];
     options.sort((a,b)=>Number(b.rank===rank)-Number(a.rank===rank));
     let chosen=null,overlaps=0;
     for(const hit of options){
       if(results.some(x=>x.clip&&x.clip.sourceSha256===hit.clip.sourceSha256&&x.clip.startUs<hit.clip.endUs&&x.clip.endUs>hit.clip.startUs)){overlaps++;continue}
       if(!verified.has(hit.thumb)){await verifyFrame(hit,signal);verified.add(hit.thumb)}
       chosen=hit;break;
     }
     results.push({rank:chosen?.rank||null,clip:chosen?.clip||null,frame:chosen?.frameUs??null,overlaps,available:options.length});
   }
   trials[arm]=results;
 }
 const pool=[];
 for(const options of prepared){
   const eligible=[];
   for(const hit of options.filter(Boolean)){
     if(!verified.has(hit.thumb)){await verifyFrame(hit,signal);verified.add(hit.thumb)}
     eligible.push({rank:hit.rank,clip:hit.clip,event:hit.eventId,frame:hit.frameUs});
   }
   pool.push(eligible);
 }
 return {trials,decoded:verified.size,pool,bounds:runs.map(r=>[r.sourceSha256,r.sourceClock.videoStartUs,Math.min(r.durationUs,r.sourceClock.videoEndUs??r.durationUs)])};
}"""


def verified(name):
    p = W / (name + ".json")
    raw = p.read_bytes()
    assert hashlib.sha256(raw).hexdigest() == p.with_suffix(".json.sha256").read_text()
    return json.loads(raw)


def run(url):
    study = verified("s01-guard")
    base = verified("r03")
    assert study["input"] == (W / "r03.json.sha256").read_text()
    results = {}
    with (
        sync_playwright() as pw,
        httpx.Client(base_url=url, headers={"Origin": url}, trust_env=False, timeout=120) as client,
    ):
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page()
        page.route(
            "**/*",
            lambda route: (
                route.continue_()
                if route.request.url.startswith(url + "/") and route.request.method == "GET"
                else route.abort()
            ),
        )
        page.goto(url + "/studio")
        for game, project in PROJECTS.items():
            ids = base["groups"]["draft" + game]["ids"]
            runs = [
                r
                for r in client.get("/api/runs", params={"project": project})
                .raise_for_status()
                .json()["runs"]
                if r["id"] in ids
            ]
            assert len(runs) == len(ids)
            plan = json.loads((OBS / f"black22-{game}-plan.json").read_bytes())["rows"]
            for mode in ("semantic", "hybrid"):
                rows = [
                    x
                    for x in study["rows"]
                    if x["kind"] == "draft" and x["game"] == game and x["mode"] == mode
                ]
                for r, line in zip(rows, plan, strict=True):
                    assert r["query"] == line["text"]
                    r["frames"] = line["frames"]
                value = page.evaluate(JS, dict(project=project, runs=runs, rows=rows))
                results[game + "-" + mode] = value
                print(
                    game,
                    mode,
                    value["decoded"],
                    [
                        (
                            k,
                            sum(bool(x["clip"]) for x in a),
                            sum(x["overlaps"] for x in a),
                            sum(
                                x["clip"] != y["clip"]
                                for x, y in zip(a, value["trials"]["first"], strict=True)
                            ),
                        )
                        for k, a in value["trials"].items()
                    ],
                    flush=True,
                )
        browser.close()
    raw = json.dumps(
        dict(version=1, input=(W / "s01-guard.json.sha256").read_text(), results=results)
    ).encode()
    (W / "s01-pool.json").write_bytes(raw)
    (W / "s01-pool.json.sha256").write_text(hashlib.sha256(raw).hexdigest(), encoding="ascii")


if __name__ == "__main__":
    server = create_server("127.0.0.1", 0, Path.cwd())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        run(f"http://127.0.0.1:{server.server_port}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
