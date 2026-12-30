"""T01. Measure the two local SAPI clocks for a controlled damage reading."""

import json
import runpy
import subprocess
import sys
import wave
from pathlib import Path
from tempfile import mkdtemp

import numpy as np

s = runpy.run_path(str(Path(__file__).with_name("inspect-shot-events.py")))
LINES = [
    ("看左边，六连击，累计四千九百一十四点。", "四千九百一十四", 4914),
    ("这次十二连击，累计九千七百八十二点。", "九千七百八十二", 9782),
]


def run(root):
    out = Path(mkdtemp(dir=root, prefix="voice-"))
    print(out, flush=True)
    jobs = []
    voice = "Microsoft Huihui Desktop"
    for text, _term, value in LINES:
        for hz in (16000, 22050):
            jobs.append(
                dict(
                    text=text,
                    rate=1,
                    voice=voice,
                    sampleRate=hz,
                    path=str(out / f"{value}-{hz}.wav"),
                )
            )
    p = out / "input.json"
    p.write_text(json.dumps(jobs), encoding="ascii")
    script = Path(__file__).with_name("measure-shot-words.ps1")
    subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-File", str(script), "-File", str(p)],
        check=True,
        timeout=90,
    )
    rows = []
    for text, term, value in LINES:

        def events(hz, value=value):
            return [
                tuple(map(int, line.split()))
                for line in (out / f"{value}-{hz}.wav.txt").read_text().splitlines()
            ]

        path = out / f"{value}-22050.wav"
        with wave.open(str(path)) as f:
            assert (f.getframerate(), f.getnchannels(), f.getsampwidth()) == (22050, 1, 2)
            n = f.getnframes()
            signal = np.frombuffer(f.readframes(n), dtype="<i2")
        words = []
        for (a, b, t), (c, h, u) in zip(events(16000), events(22050), strict=True):
            assert (a, b) == (c, h) and abs(t - u * 16000 / 22050) < 100000
            words.append((a, text[a : a + b], t / 1e7))
        print(value, n / 22050, words, flush=True)
        start = text.index(term)
        onset = next(t for a, _, t in words if a == start)
        end = next(t for a, _, t in words if a == start + len(term))
        last = int(np.where(abs(signal.astype(float)) > 250)[0][-1])
        assert onset < end < last / 22050
        rows.append(
            dict(
                value=value,
                text=text,
                words=words,
                samples=n,
                term=term,
                onset=onset,
                end=end,
                last=last,
                sha=s["sha"](path),
            )
        )
    s["s"]["lib"]["save"](
        out / "voice.json", dict(schemaVersion=1, voice=voice, rate=1, rows=rows, input=s["sha"](p))
    )


if __name__ == "__main__":
    run(Path(sys.argv[1]))
