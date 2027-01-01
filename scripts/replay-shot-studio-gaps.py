"""R03: run the same Studio sentence search as the gap button. Isolate the local search history."""

import argparse
import runpy
import threading
from pathlib import Path
from tempfile import mkdtemp
from unittest.mock import patch

import httpx
from playwright.sync_api import sync_playwright

from gamingcreator.infrastructure import retrieval_runtime
from gamingcreator.ui.server import create_server

d = runpy.run_path(str(Path(__file__).with_name("replay-shot-drafts.py")))
lib = d["script"]("probe-shot-library")
sha = lib["sha"]
JS = """async ({project,runs,lines})=>{
 const api=await import('/assets/studio/api.js');
 const {findAll}=await import('/assets/studio/script-first.js');
 const signal=new AbortController().signal,sources=[],trace=[];
 for(const run of runs){
   const view=await api.inspect(project,run.id,signal);
   if(!run.completedEligible||!run.sourceClock||!api.matchesInspection(view,project,run))throw Error('unavailable input');
   sources.push({view,run});
 }
 const rows=await findAll(project,sources,lines,signal,trace);
 return {rows,trace};
}"""
ONE = """async ({project,runs,row,mode})=>{
 const {sentenceOptions}=await import('/assets/studio/script_visual.js');
 const start=performance.now();
 const r=await sentenceOptions(project,runs.map(run=>({run})),row,new AbortController().signal,mode);
 const expose=({run,candidate:c})=>({rank:c.rank,run:run.id,source:run.sourceSha256,start:c.startUs,end:c.endUs,event:c.eventId,facts:c.displayFacts||c.observableFacts});
 return {search:r.search.searchId,digest:r.search.searchSha256,ms:performance.now()-start,initial:r.hits.map(expose),extra:r.more.map(expose)};
}"""


def run(url, out, previous=None):
    mode = "semantic" if previous else "hybrid"
    if previous:
        digest = sha(previous)
        assert digest == previous.with_suffix(".sha256").read_text()
        prior = d["read"](previous)
        assert (
            prior["scope"] == sha(d["W"] / "r03.json") and prior.get("mode", "hybrid") == "hybrid"
        )
    scope = d["verified"]("r03")
    summary = {}
    with (
        sync_playwright() as pw,
        httpx.Client(base_url=url, trust_env=False, timeout=120) as client,
    ):
        b = pw.chromium.launch(channel="msedge")
        page = b.new_page()

        def allow(route):
            req = route.request
            if req.url.startswith(url + "/") and (
                req.method == "GET"
                or req.url == url + "/api/search-project"
                and req.method == "POST"
            ):
                route.continue_()
            else:
                route.abort()

        page.route("**/*", allow)
        page.goto(url + "/studio")
        for game, project in d["studio"]["PROJECTS"].items():
            data = d["lock"](game)
            ids = scope["groups"]["draft" + game]["ids"]
            runs = [
                r
                for r in client.get("/api/runs", params={"project": project})
                .raise_for_status()
                .json()["runs"]
                if r["id"] in ids
            ]
            assert len(runs) == len(ids)
            for r in runs:
                media = d["read"](Path(project) / "runs" / r["id"] / "media/media-manifest.json")[
                    "media"
                ]
                assert sha(Path(media["sourcePath"])) == r["sourceSha256"] == media["sha256"]
            if previous:
                base = prior["results"][game]
                assert base["voice"] == data["voiceSha"] and base["receipt"] == data["receipt"]
                assert len(base["rows"]) == len(data["lines"])
                result = dict(
                    rows=data["lines"], trace=[dict(outcome="emptyHybrid")] * len(data["lines"])
                )
            else:
                result = page.evaluate(JS, dict(project=project, runs=runs, lines=data["lines"]))
            records = []
            for i, (r, t) in enumerate(zip(result["rows"], result["trace"], strict=True)):
                assert r["text"] == data["lines"][i]["text"]
                if previous:
                    old = base["rows"][i]
                    assert old["text"] == r["text"] and old["frames"] == r["frames"]
                    if old["initial"] or old["extra"] or old["status"] != "noPhrase":
                        continue
                line = dict(
                    number=i + 1,
                    text=r["text"],
                    frames=r["frames"],
                    status=t["outcome"],
                    initial=[],
                    extra=[],
                )
                if previous or r["choice"] is None:
                    line.update(
                        page.evaluate(ONE, dict(project=project, runs=runs, row=r, mode=mode))
                    )
                    path = out / (line["search"] + ".json")
                    assert sha(path) == path.with_suffix(".sha256").read_text()
                    assert d["read"](path)["mode"] == mode
                    assert d["read"](path)["query"] == line["text"].strip()
                records.append(line)
                if (i + 1) % 10 == 0:
                    print(game, i + 1, flush=True)
            summary[game] = dict(voice=data["voiceSha"], receipt=data["receipt"], rows=records)
            lib["save"](out / (game + ".json"), dict(schemaVersion=1, **summary[game]))
            print(
                game,
                len(records),
                sum(bool(x["initial"]) for x in records),
                sum(bool(x["extra"]) for x in records),
                sum(len(x["extra"]) for x in records),
                [x["number"] for x in records if not x["initial"] and not x["extra"]],
                flush=True,
            )
        b.close()
    lib["save"](
        out / "summary.json",
        dict(
            schemaVersion=1,
            mode=mode,
            parent=digest if previous else None,
            scope=sha(d["W"] / "r03.json"),
            results=summary,
        ),
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--empty-from", type=Path, help="Hybrid summary.json to retry empty sentences only"
    )
    args = parser.parse_args()
    out = Path(mkdtemp(dir=d["W"], prefix="studio-gaps-"))
    print(out, flush=True)
    server = create_server("127.0.0.1", 0, Path.cwd())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()

    def record(project, document):
        lib["save"](out / (document["searchId"] + ".json"), document)

    try:
        with patch.object(retrieval_runtime, "write_project_search", record):
            run(f"http://127.0.0.1:{server.server_port}", out, args.empty_from)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
