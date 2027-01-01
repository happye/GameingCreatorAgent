"""Use local Windows speech progress events for a numeric timing diagnostic."""

import base64
import json
import runpy
import subprocess
import wave
from pathlib import Path
from tempfile import mkdtemp

lib = runpy.run_path(str(Path(__file__).with_name("probe-shot-library.py")))
PS = r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Speech
$voice=New-Object System.Speech.Synthesis.SpeechSynthesizer
$voice.SelectVoice('Microsoft Huihui Desktop')
$voice.Rate=2
$format=New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono)
$req=[IO.File]::ReadAllText('lines.json',[Text.Encoding]::UTF8)|ConvertFrom-Json
foreach($line in $req.lines){
 $voice.SetOutputToWaveFile([IO.Path]::GetFullPath($line.key+'.wav'),$format)
 $id='progress'+$line.key
 Register-ObjectEvent -InputObject $voice -EventName SpeakProgress -SourceIdentifier $id | Out-Null
 $voice.Speak($line.text)
 $voice.SetOutputToNull()
 $words=@(Get-Event -SourceIdentifier $id | ForEach-Object {
    $a=$_.SourceEventArgs
    @{start=$a.CharacterPosition;length=$a.CharacterCount;text=$a.Text;us=[long]($a.AudioPosition.Ticks/10)}
 })
 Unregister-Event -SourceIdentifier $id
 $data=@{voice=$voice.Voice.Name;rate=$voice.Rate;words=$words}
 [IO.File]::WriteAllText($line.key+'.txt',($data|ConvertTo-Json -Depth 5 -Compress),[Text.Encoding]::UTF8)
}
$voice.Dispose()
"""


def main():
    out = Path(mkdtemp(dir=Path(".cache/scratch/shot95"), prefix="word-time-"))
    print(out, flush=True)
    lines = []
    for n, left, right in [(65, "六十四", "六十五"), (66, "六十五", "六十六")]:
        for kind, text, keyword in [
            ("total", f"这颗到手，{right}颗了。", right),
            ("change", f"从{left}变成{right}颗。", left + "变成" + right),
        ]:
            lines.append(dict(key=kind + str(n), text=text, keyword=keyword))
    lib["save"](out / "lines.json", dict(schemaVersion=1, lines=lines))
    subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-NonInteractive",
            "-EncodedCommand",
            base64.b64encode(PS.encode("utf-16-le")).decode(),
        ],
        cwd=out,
        check=True,
    )
    results = {}
    for line in lines:
        key = line["key"]
        p = out / (key + ".wav")
        with wave.open(str(p)) as w:
            assert w.getframerate() == 16000 and w.getnchannels() == 1 and w.getsampwidth() == 2
            duration = round(w.getnframes() * 1e6 / w.getframerate())
        data = json.loads((out / (key + ".txt")).read_text("utf-8-sig"))
        print(key, duration, [(x["start"], x["text"], x["us"]) for x in data["words"]])
        results[key] = dict(**data, **line, duration=duration, sha=lib["sha"](p))
    lib["save"](
        out / "timing.json",
        dict(schemaVersion=1, lines=results, input=lib["sha"](out / "lines.json")),
    )


if __name__ == "__main__":
    main()
