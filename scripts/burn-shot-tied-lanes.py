"""Render only unseen subtitle sequences. Reuse line-ending-equivalent previous ASS when possible."""

import asyncio
import runpy
import sys
from pathlib import Path

b = runpy.run_path(str(Path(__file__).with_name("burn-shot-subtitles.py")))
s = b["s"]
read, sha = s["read"], s["sha"]


async def main(peer, burn):
    assert peer.parent == burn.parent
    folder = peer.parents[3]
    d = read(folder / "drafts.json")
    for game in ("atom", "town"):
        plan = d["games"][game]
        selected = read(peer / (game + ".json"))
        assert selected["source"] == sha(peer.parent / (game + ".json"))
        script = s["script"](plan, selected["plan"]["lanes"])
        rec = read(folder / (game + ".json"))
        original = folder / (game + ".mp4")
        assert sha(original) == rec["video"] and sha(folder / "drafts.json") == rec["input"]
        video = peer / (game + ".mp4")
        ass = video.with_suffix(".ass")
        for key in ("lane0", "stable", "local"):
            path = burn / f"{game}-{key}.ass"
            saved = read(path.with_suffix(".json"))
            assert saved["source"] == selected["source"] and saved["subtitle"] == sha(path)
            if path.read_text(encoding="utf8") == script:
                ass = path
                video = ass.with_suffix(".mp4")
                assert saved["video"] == sha(video)
                break
        else:
            ass.write_text(script, encoding="utf8")
            await s["encode"](video, ass, rec["frames"], original)
        assert b["audio"](original) == b["audio"](video)
        print(game, video.name, flush=True)
        s["s"]["lib"]["save"](
            peer / (game + "-export.json"),
            dict(
                schemaVersion=1,
                source=sha(peer / (game + ".json")),
                file=video.as_posix(),
                sha=sha(video),
                subtitle=sha(ass),
            ),
        )


if __name__ == "__main__":
    asyncio.run(main(*map(Path, sys.argv[1:])))
