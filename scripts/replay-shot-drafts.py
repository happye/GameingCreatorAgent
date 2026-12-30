"""Replay locked drafts on identical eligible sources. Never substitute a different game."""

import runpy
import threading
import wave
from pathlib import Path
from tempfile import mkdtemp

import httpx
from playwright.sync_api import sync_playwright

from gamingcreator.ui.server import create_server


def script(name):
    return runpy.run_path(str(Path(__file__).with_name(name + ".py")))


studio = script("replay-shot-choice")
alloc = script("compare-shot-allocation")
choice = script("compare-shot-choice")
W = studio["W"]
verified = studio["verified"]
read = choice["read"]
sha = script("probe-shot-library")["sha"]
A_JS = """async ({project,runs,lines})=>{
 const client=await import('/assets/studio/api.js');
 const {findAll}=await import('/assets/studio/script-first.js');
 const signal=new AbortController().signal,sources=[],trace=[];
 for(const run of runs){
 const view=await client.inspect(project,run.id,signal);
 if(!run.completedEligible||!run.sourceClock||!client.matchesInspection(view,project,run))throw Error('ineligible');
 sources.push({view,run});
 }
 await findAll(project,sources,lines,signal,trace);
 return trace;
}"""


def rank_hit(hit, check, used, mode):
    c = hit["clip"]
    repeated = alloc["duration"](hit) + alloc["allocated"](used) - alloc["allocated"]([*used, hit])
    if c["sourceSha256"] != check["source"]:
        raise ValueError("source mismatch")
    return dict(
        **hit,
        mode=mode,
        repeatUs=repeated,
        missing=check["missing"],
        overlap=check["overlap"],
        hold=check["hold"],
        facts=check["facts"],
    )


def loop(inputs, used):
    trace = []
    choices = []
    for mode, row, pool in inputs:
        options = [rank_hit(hit, row["checks"][hit["rank"] - 1], used, mode) for hit in pool]
        trace.append(dict(mode=mode, returned=len(options)))
        choices.extend(options)
        if any(not (h["repeatUs"] or h["hold"] or h["missing"]) for h in options):
            break
    if not choices:
        return trace, None, None
    pick = min(
        choices,
        key=lambda h: (
            bool(h["missing"]),
            h["hold"],
            bool(h["repeatUs"]),
            h["rank"],
            h["repeatUs"],
        ),
    )
    return trace, choices[0], pick


def review(text, pick, legacy):
    if not pick:
        return dict(reason="无入选区间")
    records = [r for r in legacy if r["text"] == text and r["clip"] == pick["clip"]]
    if not records:
        return dict(reason="无同句同源同区间的审片回执")
    agree = all(set(r["votes"].values()) == {"支持"} for r in records)
    return dict(
        reason="三次均支持" if agree else "旧判断不一致或不支持",
        ids=[r["id"] for r in records],
        votes=[r["votes"] for r in records],
        accepted=agree,
    )


def lock(game):
    plan = read(studio["OBS"] / f"black22-{game}-plan.json")
    a = plan["asset"]
    folder = Path(".cache/workspace/creations/jobs") / a["assetJobId"] / "result"
    receipt = folder / "receipt.json"
    assert sha(receipt) == a["receiptSha256"]
    v = read(receipt)
    wav = folder / "narration.wav"
    assert sha(wav) == v["wavSha256"]
    with wave.open(str(wav)) as f:
        assert (
            f.getframerate() == v["audio"]["sampleRate"] == 22050
            and f.getnframes() == v["audio"]["sampleCount"]
        )
    lines = []
    offset = sample = char = 0
    for row, span in zip(plan["rows"], v["captionSpans"], strict=True):
        assert row["text"] == span["text"] and row["startFrame"] == offset
        end = span["endSample"]
        assert offset + row["frames"] == (end + 734) // 735
        text = row["text"]
        lines.append(
            dict(
                text=text,
                frames=row["frames"],
                keyword="",
                offset=offset,
                chars=[char, char + len(text)],
                samples=[sample, end],
            )
        )
        sample = end
        char += len(text)
        offset += row["frames"]
    assert sample == v["audio"]["sampleCount"]
    return dict(wav=str(wav), voiceSha=v["wavSha256"], receipt=a["receiptSha256"], lines=lines)


def run(url, folder):
    base = verified("r03")
    study = verified("s01-guard")
    pools = verified("s01-pool")
    assert pools["input"] == sha(W / "s01-guard.json") and study["input"] == sha(W / "r03.json")
    legacy = choice["legacy"]()
    assert legacy == study["legacy"]
    result = dict(schemaVersion=1, pool=sha(W / "s01-pool.json"), games={})
    with (
        sync_playwright() as pw,
        httpx.Client(base_url=url, trust_env=False, timeout=120) as client,
    ):
        b = pw.chromium.launch(channel="msedge")
        page = b.new_page()
        page.route(
            "**/*",
            lambda r: (
                r.continue_()
                if r.request.url.startswith(url + "/") and r.request.method == "GET"
                else r.abort()
            ),
        )
        page.goto(url + "/studio")
        for game, project in studio["PROJECTS"].items():
            data = lock(game)
            ids = base["groups"]["draft" + game]["ids"]
            runs = [
                r
                for r in client.get("/api/runs", params={"project": project})
                .raise_for_status()
                .json()["runs"]
                if r["id"] in ids
            ]
            assert len(runs) == len(ids)
            sources = {}
            for r in runs:
                m = read(Path(project) / "runs" / r["id"] / "media/media-manifest.json")["media"]
                assert sha(Path(m["sourcePath"])) == r["sourceSha256"] == m["sha256"]
                sources[r["id"]] = m
            data["sources"] = sources
            traces = page.evaluate(A_JS, dict(project=project, runs=runs, lines=data["lines"]))
            modes = ["hybrid", "semantic"]
            sets = {
                mode: [
                    r
                    for r in study["rows"]
                    if r["game"] == game and r["kind"] == "draft" and r["mode"] == mode
                ]
                for mode in modes
            }
            used = []
            for i, (line, a) in enumerate(zip(data["lines"], traces, strict=True)):
                inputs = []
                for mode in modes:
                    row = sets[mode][i]
                    assert row["query"] == line["text"] == a["text"]
                    pool = pools["results"][game + "-" + mode]["pool"][i]
                    for hit in pool:
                        c = hit["clip"]
                        assert (
                            c["sourceSha256"] == sources[c["runId"]]["sha256"]
                            and alloc["duration"](hit) == (line["frames"] * 1000000 + 29) // 30
                        )
                    inputs.append((mode, row, pool))
                trace, first, pick = loop(inputs, used)
                used.append(pick)
                line.update(
                    A=a,
                    B=dict(trace=trace, first=first, pick=pick),
                    C=review(line["text"], pick, legacy),
                )
            data["summary"] = alloc["summarize"](used)
            result["games"][game] = data
            print(
                game,
                data["summary"],
                sum(bool(line["A"]["clip"]) for line in data["lines"]),
                sum(bool(line["C"].get("ids")) for line in data["lines"]),
                flush=True,
            )
        b.close()
    script("probe-shot-library")["save"](folder / "drafts.json", result)


if __name__ == "__main__":
    folder = Path(mkdtemp(dir=W, prefix="drafts-"))
    print(folder, flush=True)
    server = create_server("127.0.0.1", 0, Path.cwd())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        run(f"http://127.0.0.1:{server.server_port}", folder)
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
