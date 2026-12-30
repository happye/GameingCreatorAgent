"""R03. Exercise the actual Studio findAll and browser frame decoder with in-memory OCR events."""

import runpy
import sys
import threading
from pathlib import Path
from tempfile import mkdtemp
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import sync_playwright

from gamingcreator.ui.server import create_server

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))
JS = """async ({source,cases,damageStudy})=>{
 const {findAll}=await import('/assets/studio/script-first.js');
 const out=[],signal=new AbortController().signal;
 for(const item of cases){
  const trace=[];
  const [r]=await findAll("numbers",[source],[{text:item.text,keyword:item.keyword,frames:60}],signal,trace,{damageStudy});
  if(r.text!==item.text||trace[0].unchecked<0)throw Error("unexpected replay");
  out.push({...item,term:trace[0].term,outcome:trace[0].outcome,hit:r.choice?.frameId??null,clip:r.choice?.clip??null})
 }
 return out;
}"""


def inputs(root):
    numbers = s["read"](root / "numbers.json")
    assert numbers["parent"] == s["sha"](root.parent / "search.json")
    loc = s["read"](root.parent / "search.json")
    src = s["read"](root.parent.parents[3] / (loc["source"] + ".json"))
    assert s["sha"](Path(src["path"])) == loc["source"]
    ts = src["times"]
    duration = src["identity"]["duration"]
    run = dict(
        id="local-ocr",
        sourceSha256=loc["source"],
        durationUs=duration,
        sourceName=Path(src["path"]).name,
        sourceClock=dict(durationUs=duration, videoStartUs=ts[0], videoEndUs=ts[-1]),
    )
    frames = {}
    values = {}
    events = []
    refs = []
    for k, x in numbers["records"].items():
        if x["value"] is None:
            continue
        p = root / f"roi-{k}.png"
        assert x["sha"] == s["sha"](p)
        i = int(k)
        values[k] = x["value"]
        frames[k] = p
        refs.append(dict(id=k, kind="image", startUs=ts[i]))
        events.append(dict(eventId="n" + k, startUs=ts[i], endUs=ts[i + 1], evidenceIds=[k]))
    return (
        dict(
            run=run,
            view=dict(
                media=dict(videoUrl=""),
                timeline=sorted(events, key=lambda x: x["startUs"]),
                evidence=refs,
            ),
        ),
        frames,
        values,
    )


def cases(values):
    for value in sorted(set(values.values())):
        for kind, text in [
            ("plain", f"累计伤害达到{value}点"),
            ("grouped", f"累计伤害达到{value:,}点"),
            ("alias", f"总伤害为{value:,}"),
            ("label", f"累计伤害 DAMAGE {value}"),
            ("lead", f"看左边，累计伤害达到{value}点"),
            ("deny", f"累计伤害不是{value}点"),
            ("manual", f"累计伤害达到{value:,}点"),
        ]:
            yield dict(
                text=text, keyword=str(value) if kind == "manual" else "", kind=kind, value=value
            )


def run(root, url):
    source, frames, values = inputs(root)
    ref = s["read"](root.parents[1] / "bind.json")
    absent = {
        v for group in ref["references"].values() for i, v in group.items() if int(i) > 326
    } - set(values.values())
    requests = list(cases(values))
    for v in sorted(absent):
        for text in (
            f"累计伤害达到{v}点",
            f"累计伤害达到{v:,}点",
            f"总伤害为{v:,}",
            f"累计伤害 DAMAGE {v}",
        ):
            requests.append(dict(text=text, keyword="", kind="absent", value=v))
    out = Path(mkdtemp(dir=root, prefix="studio-"))
    print(out, flush=True)

    def serve(route):
        k = parse_qs(urlsplit(route.request.url).query)["id"][0]
        route.fulfill(path=frames[k], content_type="image/png")

    allrows = {}
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="msedge")
        page = browser.new_page()
        page.route("**/api/evidence?*", serve)
        page.goto(url + "/studio")
        for form, template, study in [
            ("literal", "累计伤害达到{}点", False),
            ("ocr", "累计伤害 DAMAGE {}", False),
            ("literalStudy", "累计伤害达到{}点", True),
            ("ocrStudy", "累计伤害 DAMAGE {}", True),
        ]:
            for row in source["view"]["timeline"]:
                row["observableFacts"] = [template.format(values[row["evidenceIds"][0]])]
            rows = page.evaluate(JS, dict(source=source, cases=requests, damageStudy=study))
            allrows[form] = rows
            for kind in dict.fromkeys(x["kind"] for x in rows):
                group = [x for x in rows if x["kind"] == kind]
                print(
                    form,
                    kind,
                    sum(bool(x["hit"]) for x in group),
                    sum(values.get(x["hit"]) == x["value"] for x in group),
                    group[-1]["term"],
                )
        browser.close()
    s["s"]["lib"]["save"](
        out / "studio.json",
        dict(
            schemaVersion=1,
            parent=s["sha"](root / "numbers.json"),
            reference=s["sha"](root.parents[1] / "bind.json"),
            values=values,
            results=allrows,
        ),
    )


if __name__ == "__main__":
    server = create_server("127.0.0.1", 0, Path.cwd())
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        run(Path(sys.argv[1]), f"http://127.0.0.1:{server.server_port}")
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
