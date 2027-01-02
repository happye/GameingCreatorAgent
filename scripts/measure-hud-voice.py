"""Recover Windows speech word offsets only when the saved waveform matches."""

import argparse
import json
import runpy
import subprocess
from pathlib import Path

tools = runpy.run_path(str(Path(__file__).with_name("align-shot-words.py")))
lib = runpy.run_path(str(Path(__file__).with_name("index-shot-evidence.py")))


def capture(job, folder):
    root = tools["JOBS"] / job / "result"
    receipt = root / "receipt.json"
    r = json.loads(receipt.read_bytes())
    wav = root / "narration.wav"
    if r["jobId"] != job or r["engine"] != "windows-sapi" or lib["digest"](wav) != r["wavSha256"]:
        raise ValueError("Expected unchanged Windows narration")
    folder.mkdir(exist_ok=False)
    requests = []
    for i, span in enumerate(r["captionSpans"]):
        for hz in (16000, 22050):
            requests.append(
                dict(
                    voice=r["voice"]["description"],
                    text=span["text"],
                    rate=0,
                    sampleRate=hz,
                    path=str((folder / f"{i}-{hz}.wav").resolve()),
                )
            )
    path = folder / "request.json"
    path.write_text(json.dumps(requests), encoding="ascii")
    subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-File",
            "scripts/measure-shot-words.ps1",
            "-File",
            str(path),
        ],
        timeout=120,
        check=True,
    )


def offsets(text, low, high, left, right, lag):
    words = []
    for i, ((pos, count, at), (j, n, alt)) in enumerate(zip(low, high, strict=True)):
        if (pos, count) != (j, n) or abs(at - alt * 16000 / 22050) >= 100000:
            raise ValueError("Speech clocks disagree")
        if i and low[i - 1][:2] == (pos, count):
            continue
        start = (left + lag) / 22050 + at / 1e7
        end = (left + lag) / 22050 + low[i + 1][2] / 1e7 if i + 1 < len(low) else right / 22050
        if start < left / 22050 or end > right / 22050 or end <= start:
            raise ValueError("Outside sentence")
        words.append(dict(text=text[pos : pos + count], start=start, end=end))
    return words


def verify(job, folder):
    root = tools["JOBS"] / job / "result"
    receipt = root / "receipt.json"
    r = json.loads(receipt.read_bytes())
    original = tools["pcm"](root / "narration.wav")
    left = 0
    spans = []
    words = []
    for i, span in enumerate(r["captionSpans"]):
        right = span["endSample"]
        lag, similarity = tools["correlate"](
            original[left:right], tools["pcm"](folder / f"{i}-22050.wav")
        )
        if abs(lag) >= 220 or not similarity > 0.995:
            raise ValueError("Regenerated speech differs from saved narration")
        clocks = [
            [
                tuple(map(int, line.split()))
                for line in (folder / f"{i}-{hz}.wav.txt").read_text().splitlines()
            ]
            for hz in (16000, 22050)
        ]
        words.extend(offsets(span["text"], *clocks, left, right, lag))
        spans.append(dict(lag=lag, similarity=similarity))
        left = right
    lib["save"](
        folder / "words.json",
        dict(
            schemaVersion=1,
            job=job,
            receipt=lib["digest"](receipt),
            request=lib["digest"](folder / "request.json"),
            engine="windows-sapi",
            spans=spans,
            result=dict(words=words),
        ),
    )


if __name__ == "__main__":
    import re

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("job")
    parser.add_argument("folder", type=Path)
    args = parser.parse_args()
    if not re.fullmatch("[a-f0-9]{32}", args.job):
        parser.error("Invalid job")
    capture(args.job, args.folder)
    verify(args.job, args.folder)
