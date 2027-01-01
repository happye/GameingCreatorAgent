"""Offline Studio replay on OCR event pairs, using real source frames and findAll. No draft writes."""

import runpy
import sys
import threading
from itertools import groupby
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import parse_qs, urlsplit

import av
from playwright.sync_api import sync_playwright

from gamingcreator.ui.server import create_server

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))
read, sha = s["read"], s["sha"]
JS = """async ({source,requests})=>{
 const {findAll}=await import('/assets/studio/script-first.js');
 const {verifyFrame}=await import('/assets/studio/crosscut.js');
 const client=await import('/assets/studio/api.js');
 const signal=new AbortController().signal,rows=[];
 const project="pickup-study";
 for(const r of requests){
  for(const frames of [30,60,90]){
   for(const mode of ['ordinary','pair','guard']){
    const trace=[];
    const text=r.text;
    const requested=/^(?:获得|拿到|拾取)([^,。！!]+?),(?:计数|数量)(?:从|由)([0-9]+)(?:变成|变为|升到|增至)([0-9]+)[。!]?$/.exec(text.normalize('NFKC').replaceAll(' ',''));
    const normalized=requested&&('获得'+requested[1]+'，计数从'+requested[2]+'变成'+requested[3]);
    const length=Math.ceil(frames*1e6/30);
    const acceptable=source.view.timeline.filter(t=>{
      if(mode==='ordinary') return true;
      if(!requested||t.observableFacts[0]!==normalized)return false;
      return mode!=='guard'||t.endUs-t.startUs-1+400000<=length;
    });
    const local={...source,view:{...source.view,timeline:acceptable}};
    const [hit]=await findAll(project,[local],[{text,keyword:mode!=='ordinary'&&requested?requested[1]:'',frames}],signal,trace);
    if(hit.text!==text)throw Error('changed text');
    const chosen=hit.choice;
    const t=acceptable.find(e=>e.eventId===chosen?.eventId);
    let margin=null;
    if(chosen){
      margin=Math.min(t.startUs-chosen.clip.startUs,chosen.clip.endUs-t.endUs+1);
      for(const id of t.evidenceIds)await verifyFrame({thumb:client.evidenceUrl(project,source.run.id,id)},signal);
      if(mode==='guard'&&margin<200000)throw Error('cut does not contain both observations');
    }
    rows.push({text,frames,mode,margin,hit:chosen?.eventId??null,clip:chosen?.clip??null,
      outcome:trace[0].outcome,available:acceptable.length});
   }
  }
 }
 return rows
}"""


def pairs(rows):
    for active, segment in groupby(rows, key=lambda x: x["score"] >= 0.9):
        if not active:
            continue
        part = list(segment)
        values = {(r["left"], r["right"]) for r in part if r["left"] and r["right"]}
        if len(values) != 1:
            continue
        before, after = next(iter(values))
        if int(after) != int(before) + 1:
            continue
        eligible = [
            (y["us"] - x["us"], x["index"], y["index"])
            for x in part
            if x["name"]
            for y in part
            if (y["left"], y["right"]) == (before, after) and 0 < y["us"] - x["us"] <= 1500000
        ]
        if eligible:
            _, first, last = min(eligible)
            yield first, last, before, after


def source_data(root, locations, out):
    d = read(locations / "locations.json")
    f = locations / "readback-gqvzrm03/readback.json"
    receipt = read(f)
    assert (
        receipt["locations"] == sha(locations / "locations.json")
        and d["source"] == receipt["inputs"]["source"]
    )
    actors = read(root.parents[1] / "drafts.json")["games"]["nikki"]["sources"]
    (m,) = [v for v in actors.values() if v["sha256"] == d["source"]]
    path = Path(m["sourcePath"])
    assert sha(path) == d["source"] and not m["originSeconds"]["numerator"]
    rows = [dict(**x, us=d["rows"][i]["us"]) for i, x in enumerate(receipt["rows"])]
    assert len(rows) == len(d["rows"]) and all(i == x["index"] for i, x in enumerate(rows))
    events = []
    refs = []
    for first, last, before, after in pairs(rows):
        ids = list(map(str, (first, last)))
        refs.extend(dict(id=str(k), kind="image", startUs=rows[k]["us"]) for k in (first, last))
        events.append(
            dict(
                eventId=f"p{first}-{last}",
                startUs=rows[first]["us"],
                endUs=rows[last]["us"] + 1,
                evidenceIds=ids,
                observableFacts=[f"获得奇想星，计数从{before}变成{after}"],
            )
        )
    targets = {rows[int(t["id"])]["frame"]: t for t in refs}
    files = {}
    with av.open(str(path)) as src:
        for i, frame in enumerate(src.decode(video=0)):
            if i in targets:
                t = targets[i]
                assert (
                    frame.pts == d["rows"][int(t["id"])]["pts"]
                    and int(frame.pts * frame.time_base * 1000000) == t["startUs"]
                )
                p = out / (t["id"] + ".png")
                s["write"](p, frame.to_ndarray(width=960, height=540, format="rgb24"))
                files[t["id"]] = p
        duration = int((frame.pts + frame.duration) * frame.time_base * 1000000)
    assert set(files) == {t["id"] for t in refs}
    clock = dict(
        durationUs=m["durationUs"],
        originUs=0,
        videoStartUs=d["rows"][0]["us"],
        videoEndUs=min(duration, m["durationUs"]),
    )
    run = dict(
        id="local-pickup",
        sourceSha256=d["source"],
        sourceName=path.name,
        sourceClock=clock,
        durationUs=m["durationUs"],
    )
    return dict(run=run, view=dict(timeline=events, evidence=refs, media=dict(videoUrl=""))), files


def requests(data):
    result = {x["claim"]: (x["key"], x["claim"] if x["positive"] else None) for x in data["rows"]}
    for text, (kind, _) in list(result.items()):
        if kind != "match":
            continue
        before, after = text.split("从")[1].split("变成")
        for alt in (
            f"拿到奇想星，数量由{before}变为{after}。",
            f"拾取奇想星，计数从{before}升到{after}",
            f"获得奇想星，计数从{before}增至{after}！",
        ):
            result[alt] = ("alias", text)
        result[f"获得奇想星，计数从{after}变成{before}"] = ("samePrefixReverse", None)
        result[f"获得奇想星，计数从{before}变成{int(after) + 3}"] = ("absent", None)
        result[text + "，并解锁装扮"] = ("extra", None)
    return result


def main(root, loc):
    data = read(root / "sentences.json")
    assert data["readback"] == sha(loc / "readback-gqvzrm03/readback.json")
    out = Path(mkdtemp(dir=root, prefix="studio-"))
    print(out, flush=True)
    source, files = source_data(root, loc, out)
    queries = requests(data)
    server = create_server("127.0.0.1", 0, Path.cwd())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        with sync_playwright() as pw:
            b = pw.chromium.launch(channel="msedge")
            p = b.new_page()
            p.route(
                "**/api/evidence?*",
                lambda r: r.fulfill(
                    path=files[parse_qs(urlsplit(r.request.url).query)["id"][0]],
                    content_type="image/png",
                ),
            )
            p.goto(f"http://127.0.0.1:{server.server_port}/studio")
            result = p.evaluate(JS, dict(source=source, requests=[dict(text=t) for t in queries]))
            b.close()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
    for r in result:
        r["kind"], r["expected"] = queries[r["text"]]
        r["actual"] = next(
            (
                e["observableFacts"][0]
                for e in source["view"]["timeline"]
                if e["eventId"] == r["hit"]
            ),
            None,
        )
        r["correct"] = r["actual"] is not None and r["actual"] == r["expected"]
    print(len(source["view"]["timeline"]), len(result))
    for mode in ("ordinary", "pair", "guard"):
        for n in (30, 60, 90):
            hits = [t for t in result if t["mode"] == mode and t["frames"] == n and t["hit"]]
            print(
                mode,
                n,
                len(hits),
                sum(t["correct"] for t in hits),
                sum(t["expected"] is None for t in hits),
                sum(t["correct"] and t["margin"] >= 200000 for t in hits),
            )
    s["s"]["lib"]["save"](
        out / "study.json",
        dict(
            schemaVersion=1,
            input=sha(root / "sentences.json"),
            source=source,
            frames={k: sha(p) for k, p in files.items()},
            results=result,
        ),
    )


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
