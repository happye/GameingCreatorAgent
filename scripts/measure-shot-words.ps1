param([Parameter(Mandatory=$true)][string]$File)
$ErrorActionPreference="Stop"
Add-Type -AssemblyName System.Speech
Add-Type -ReferencedAssemblies System.Speech -TypeDefinition @"
using System;
using System.Speech.Synthesis;
using System.Speech.AudioFormat;
using System.Collections.Generic;
public class MeasuredCaption {
 public static string[] Run(string text,int rate,int sampleRate,string path,string voice){
 var events=new List<string>();
 using(var speaker=new SpeechSynthesizer()){
 speaker.SelectVoice(voice);
 speaker.Rate=rate;
 speaker.SetOutputToWaveFile(path,new SpeechAudioFormatInfo(sampleRate,AudioBitsPerSample.Sixteen,AudioChannel.Mono));
 speaker.SpeakProgress+=(s,e)=>events.Add(e.CharacterPosition+" "+e.CharacterCount+" "+e.AudioPosition.Ticks);
 speaker.Speak(text);
 }
 return events.ToArray();
 }
}
"@
foreach($r in (Get-Content -Raw -Encoding UTF8 -LiteralPath $File|ConvertFrom-Json)){
 [MeasuredCaption]::Run($r.text,$r.rate,$r.sampleRate,$r.path,(($r.voice -split " - ")[0])) | Set-Content -LiteralPath ($r.path+'.txt') -Encoding ASCII
}
