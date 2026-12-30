"""Check the new timing rule against all original V02 clocks and stored baseline selections."""

import json
import runpy
import sys
from fractions import Fraction
from pathlib import Path

import av

p = runpy.run_path(str(Path(__file__).with_name("preserve-shot-coverage.py")))
m = p["m"]
s = m["s"]
sha = p["sha"]


def main(folder):
    w = s["alloc"]["W"]
    d = s["alloc"]["verified"]("v02")
    cuts = json.loads((w.parent / "observations/cuts.json").read_bytes())
    result = {}
    for k, r in d["results"].items():
        path = Path(cuts[k]["manifest"])
        assert sha(path) == r["manifest"]
        mf = json.loads(path.read_bytes())
        media = mf["media"]
        src = Path(media["sourcePath"])
        assert sha(src) == r["source"] == media["sha256"]
        times = []
        with av.open(str(src)) as c:
            v = c.streams.video[0]
            v.thread_type = "AUTO"
            v.thread_count = 4
            origin = Fraction(**media["originSeconds"])
            for f in c.decode(video=0):
                us = int((f.pts * f.time_base - origin) * 1000000)
                if 0 <= us < media["durationUs"]:
                    times.append(us)
        base = [x["sourceUs"] for x in mf["images"]]
        assert (
            times == sorted(set(times))
            and set(base) <= set(times)
            and base == r["variants"]["fixed"]["times"]
        )
        item = dict(
            times=times, base=base, identity=dict(duration=media["durationUs"]), edges=r["edges"]
        )
        fixed = m["report"](item, base)
        assert fixed["short"] == r["variants"]["fixed"]["short"]
        guard = p["optimize"](item)
        result[k] = {
            name: m["report"](item, lst)
            for name, lst in dict(
                fixed=base,
                previous=r["variants"]["missingGuard"]["times"],
                guard=guard,
                add=p["fill"](item, base),
                guardAdd=p["fill"](item, guard),
            ).items()
        }
        print(k, len(times), flush=True)
    m["summarize"](result)
    s["lib"]["save"](
        folder / "prior.json", dict(schemaVersion=1, input=sha(w / "v02.json"), rows=result)
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]))
