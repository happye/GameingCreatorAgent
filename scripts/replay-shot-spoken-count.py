"""Exercise the real browser matcher, using only observations and narration until after selection."""

import json
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

r = runpy.run_path(str(Path(__file__).with_name("extend-shot-award-studio.py")))
scope = runpy.run_path(str(Path(__file__).with_name("shot-count-scope.py")))
q = runpy.run_path(str(Path(__file__).with_name("shot-spoken-count.py")))
s = r["v"]["r"]
read, sha = r["read"], r["sha"]
JS = """async ({source,requests})=>{
 const {findAll}=await import('/assets/studio/script-first.js')
 const {verifyFrame}=await import('/assets/studio/crosscut.js')
 const api=await import('/assets/studio/api.js')
 const signal=new AbortController().signal,output=[];
 for(const {text,arms} of requests){
  const results={}
  for(const [arm,decision] of Object.entries(arms)){
   const timeline=source.view.timeline.filter(e=>arm==='ordinary'||decision==='any'||(decision&&e.observableFacts[0].endsWith('变成'+decision)))
   const local={...source,view:{...source.view,timeline}};
   const trace=[]
   const [hit]=await findAll('pickup-study',[local],[{text,frames:60,keyword:arm==='ordinary'?'':'奇想星'}],signal,trace)
   if(hit.text!==text)throw Error('script changed')
   const choice=hit.choice;
   const t=timeline.find(e=>e.eventId===choice?.eventId)
   if(choice){
    if(choice.clip.startUs>t.startUs||choice.clip.endUs<t.endUs)throw Error('incomplete clip')
    for(const id of t.evidenceIds)await verifyFrame({thumb:api.evidenceUrl('pickup-study',source.run.id,id)},signal)
   }
   results[arm]={outcome:trace[0].outcome,decision,term:trace[0].term,event:t?.eventId??null,clip:choice?.clip??null,value:t?.observableFacts[0].split('变成')[1]??null}
  }
  output.push(results)
 }
 return output
}"""


def model(root, path):
    plan = read(path / "plan.json")
    assert plan["inputs"] == [sha(root / "sentences.json")]
    texts = read(root / "sentences.json")["texts"]
    out = {}
    receipts = []
    seconds = 0
    for j, group in enumerate(plan["groups"]):
        f = path / f"batch-{j}.json"
        b = read(f)
        assert b["parent"] == sha(path / "plan.json")
        receipt = json.loads(b["raw"].removesuffix("[end of text]").strip())
        for (_, i, t), value in zip(group, receipt, strict=True):
            assert texts[i] == t and i not in out and type(value) is int
            out[i] = {0: None, 1: "any", 65: "65", 66: "66"}[value]
        receipts.append(sha(f))
        seconds += b["seconds"]
    return dict(
        decisions=[out[i] for i in range(len(texts))],
        plan=sha(path / "plan.json"),
        receipts=receipts,
        seconds=seconds,
    )


def score(results, labels):
    scores = {}
    assert len(results) == len(labels)
    for arm in results[0]:
        tally = dict(right=0, wrong=0, miss=0, falsePositive=0, reject=0)
        for answers, y in zip(results, labels, strict=True):
            v = answers[arm]["value"]
            if y == "no":
                key = "falsePositive" if v else "reject"
            elif not v:
                key = "miss"
            elif y == "any" or y == v:
                key = "right"
            else:
                key = "wrong"
            tally[key] += 1
        scores[arm] = tally
    return scores


def main(root, *paths):
    study = read(root.parent / "study.json")
    data = read(root / "sentences.json")
    assert data["source"] == sha(root.parent / "study.json")
    models = {p.name: model(root, p) for p in paths}
    requests = []
    for i, text in enumerate(data["texts"]):
        arms = dict(
            ordinary=None,
            word="any" if "奇想星" in text else None,
            roles=q["target"](text),
            scope=scope["scoped"](text),
        )
        arms.update({k: v["decisions"][i] for k, v in models.items()})
        requests.append(dict(text=text, arms=arms))
    results = r["replay"](root.parent, study, JS, requests)
    truth = read(root / "labels.json")
    assert truth["input"] == sha(root / "sentences.json")
    scores = score(results, truth["labels"])
    for key, v in scores.items():
        print(key, v)
    out = Path(mkdtemp(dir=root, prefix="replay-"))
    s["lib"]["save"](
        out / "result.json",
        dict(
            schemaVersion=1,
            input=sha(root / "sentences.json"),
            labels=sha(root / "labels.json"),
            scope=sha(Path(__file__).with_name("shot-count-scope.py")),
            rules=sha(Path(__file__).with_name("shot-spoken-count.py")),
            models=models,
            results=results,
            scores=scores,
        ),
    )
    print(out)


if __name__ == "__main__":
    main(*map(Path, sys.argv[1:]))
