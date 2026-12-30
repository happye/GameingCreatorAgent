"""Burn three chosen lane sequences onto the same diagnostic pictures without re-encoding audio."""

import asyncio
import hashlib
import runpy
import sys
from pathlib import Path
from tempfile import mkdtemp

import av

s = runpy.run_path(str(Path(__file__).with_name("mask-shot-subtitles.py")))
read, sha = s["read"], s["sha"]


def audio(path):
    with av.open(str(path)) as src:
        return [
            (p.pts * p.time_base, hashlib.sha256(bytes(p)).hexdigest())
            for p in src.demux(audio=0)
            if p.size
        ]


async def main(folder, out=None):
    if not out:
        out = Path(mkdtemp(dir=folder, prefix="burn-"))
    print(out, flush=True)
    base = folder.parents[2]
    draft = read(base / "drafts.json")
    for game in ("atom", "town"):
        video = base / (game + ".mp4")
        rec = read(base / (game + ".json"))
        assert rec["input"] == sha(base / "drafts.json") and sha(video) == rec["video"]
        data = read(folder / (game + ".json"))
        assert data["inputs"] == [
            sha(p / (game + ".json")) for p in (folder.parent.parent, folder.parent)
        ]
        assert read(folder.parent / (game + ".json"))["source"] == rec["input"]
        plan = draft["games"][game]
        sound = audio(video)
        assert sound
        for key in ("lane0", "local", "stable", "control"):
            lanes = data["plans"][key]["lanes"] if key != "control" else None
            path = out / f"{game}-{key}.mp4"
            ass = path.with_suffix(".ass")
            report = path.with_suffix(".json")
            if report.exists():
                saved = read(report)
                assert (
                    saved["video"] == sha(path)
                    and saved["subtitle"] == (sha(ass) if lanes else None)
                    and saved["source"] == sha(folder / (game + ".json"))
                )
                continue
            if lanes:
                ass.write_text(s["script"](plan, lanes), encoding="utf8")
            await s["encode"](path, ass if lanes else None, rec["frames"], video)
            assert audio(path) == sound
            s["s"]["lib"]["save"](
                report,
                dict(
                    schemaVersion=1,
                    source=sha(folder / (game + ".json")),
                    subtitle=sha(ass) if lanes else None,
                    video=sha(path),
                    frames=rec["frames"],
                    audioPackets=len(sound),
                ),
            )
            print(game, key, path.stat().st_size, len(sound), flush=True)


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
