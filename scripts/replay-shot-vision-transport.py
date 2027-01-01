"""Round-trip retained V7 events through today's parser. This is not a replay of raw model replies."""

import json
import runpy
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from tempfile import mkdtemp

from gamingcreator.domain.actor_details import DetailEvidence, source_range_for_evidence
from gamingcreator.infrastructure.observations import parse_observations

s = runpy.run_path(str(Path(__file__).with_name("audit-shot-vision-transport.py")))
sha = s["sha"]
read = runpy.run_path(str(Path(__file__).with_name("check-shot-cut-evidence.py")))["verified"]


def restore(req, events):
    byid = {x.evidence_id: f"f{i}" for i, x in enumerate(req.evidence)}
    rows = [
        dict(frames=[byid[i] for i in e["evidence_ids"]], content=e["observable_facts"][0])
        for e in events
    ]
    d = parse_observations(json.dumps(dict(observations=rows)), req)
    assert not d.invalid and not d.corrected
    return json.loads(json.dumps([asdict(e) for e in d.events]))


def check_views(native, crop):
    refs = [DetailEvidence(x.evidence_id, x.sha256, x.source_time) for x in native]
    extra = DetailEvidence(
        refs[0].evidence_id.rsplit(":", 1)[0] + ":999999", crop.sha256, crop.source_time
    )
    assert source_range_for_evidence((extra,)) == source_range_for_evidence((refs[0],))
    try:
        source_range_for_evidence((refs[0], extra))
    except ValueError as e:
        assert "increasing clocks" in str(e)
    else:
        raise AssertionError("parallel views were treated as consecutive times")


def main(folder):
    report = read(folder / "audit.json")
    root = s["old"]["OUT"]
    source = root.parent.parent / "observations/cuts.json"
    assert sha(source) == report["cuts"]
    cuts = json.loads(source.read_bytes())
    groups = root.parent / "deepseek-groups"
    scope = json.loads((groups / "scope.json").read_bytes())
    locked = dict(scope["first"])
    native = dict(s["evidence"](root, cuts, "native"))
    crops = dict(s["evidence"](root, cuts, "display1"))
    for run, items in native.items():
        assert [x.sha256 for x in items] == locked[items[0].media_id]
        check_views(items, crops[run][0])
    summary = {}
    for count in (3, 5, 9):
        batches = report["cases"][f"native-{count}"]["batches"]
        detail = []
        totals = Counter()
        for b in batches:
            run, i = b["run"], b["offset"]
            prefix = f"g{count}-{run}-{i:02}"
            files = [
                groups / (prefix + "." + ext + ".json") for ext in ("begin", "finish", "events")
            ]
            begin, finish, events = [json.loads(f.read_bytes()) for f in files]
            assert begin["id"] == finish["id"] and finish["status"] == "completed"
            req = s["request"](native[run][i : i + count], cuts[run]["edges"])
            ids = [x.evidence_id for x in req.evidence]
            assert [x.sha256 for x in req.evidence] == [x["sha"] for x in b["images"]]
            for m in (begin["metadata"], finish["metadata"]):
                assert (
                    m["prompt_version"] == req.prompt_version
                    and m["schema_version"] == req.schema_version
                )
                extra = json.loads(m["execution_details"])
                assert extra["evidenceIds"] == ids and extra["inputFrames"] == count
                assert all(
                    x["cut"]
                    == (
                        j == 0
                        or any(
                            b["images"][j - 1]["us"] < edge <= x["us"]
                            for edge in extra["shotEdgesUs"]
                        )
                    )
                    for j, x in enumerate(b["images"])
                )
            out = restore(req, events)
            assert out == events, (prefix, [k for k in out[0] if out[0][k] != events[0][k]])
            usage = m["usage"]
            cited = Counter(x for e in out for x in e["evidence_ids"])
            sums = dict(
                events=len(events),
                referenced=len(cited),
                uncited=count - len(cited),
                repeated=sum(x > 1 for x in cited.values()),
                single=sum(len(x["evidence_ids"]) == 1 for x in events),
                inputTokens=usage["input_tokens"],
                outputTokens=usage["output_tokens"],
                cached=usage["cached_input_tokens"],
                corrected=extra.get("correctedRecords", 0),
                bytes=b["bodyBytes"],
            )
            totals.update(sums)
            detail.append(dict(prefix=prefix, hashes=[sha(f) for f in files], **sums))
        print(count, dict(totals))
        summary[count] = dict(batches=detail, totals=dict(totals))
    out = Path(mkdtemp(dir=folder, prefix="roundtrip-"))
    s["lib"]["save"](
        out / "report.json",
        dict(
            schemaVersion=1,
            source=sha(folder / "audit.json"),
            scope=sha(groups / "scope.json"),
            summary=summary,
        ),
    )
    print(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]))
