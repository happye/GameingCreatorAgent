# Run with Windows PowerShell 5.1 or PowerShell 7. No downloads or application startup.
$ErrorActionPreference = 'Stop'
$source = Join-Path (Split-Path -Parent $PSScriptRoot) 'desktop/host/PortableRuntime.cs'
$fixture = Join-Path ([IO.Path]::GetTempPath()) ('gamingcreator-runtime-' + [guid]::NewGuid().ToString('N'))
[IO.Directory]::CreateDirectory($fixture) | Out-Null
$utf8 = New-Object Text.UTF8Encoding($false, $true)
try {
  if ($env:OS -eq 'Windows_NT') {
    $csc = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
    $dll = Join-Path $fixture 'RuntimeProbe.dll'
    & $csc /nologo /target:library /codepage:65001 /reference:System.Runtime.Serialization.dll "/out:$dll" $source
    if ($LASTEXITCODE -ne 0) { throw 'The .NET Framework runtime helper did not compile.' }
    [Reflection.Assembly]::Load([IO.File]::ReadAllBytes($dll)) | Out-Null
    Write-Host 'Built helper with .NET Framework csc.exe.'
  } else {
    Add-Type -Path $source
    Write-Host 'Built helper with PowerShell Add-Type (not a Windows host run).'
  }
  $root = Join-Path $fixture 'portable app'
  $request = 'cpython-3.13.16-windows-x86_64-none'
  $old = [IO.Path]::GetFullPath((Join-Path $fixture "still installed/.tools/python/$request"))
  $runtime = [IO.Path]::GetFullPath((Join-Path $root ".tools/python/$request"))
  $venv = Join-Path $root '.venv/Scripts'
  foreach ($dir in @($old, $runtime, $venv, (Join-Path $root '.tools/python/aaa'))) {
    [IO.Directory]::CreateDirectory($dir) | Out-Null
    [IO.File]::WriteAllText((Join-Path $dir 'python.exe'), 'NOT EXECUTABLE', $utf8)
  }
  $manifest = Join-Path $root 'toolchain.json'
  $pin = '{"schemaVersion":1,"platform":"windows-x86_64","python":{"version":"3.13.16","request":"cpython-3.13.16-windows-x86_64-none"}}'
  [IO.File]::WriteAllText($manifest, $pin, $utf8)
  $config = Join-Path $root '.venv/pyvenv.cfg'
  $initial = "home = $old`r`nversion_info = 3.13.16`r`ninclude-system-site-packages = false`r`n"
  [IO.File]::WriteAllText($config, $initial, $utf8)
  [PortableRuntime]::Relocate($root)
  $expected = $initial.Replace($old, $runtime)
  if ([IO.File]::ReadAllText($config) -cne $expected) { throw 'Did not choose pinned local interpreter.' }
  [IO.File]::SetLastWriteTimeUtc($config, [datetime]'2001-01-01T00:00:00Z')
  $before = [IO.File]::GetLastWriteTimeUtc($config)
  [PortableRuntime]::Relocate($root)
  if ([IO.File]::GetLastWriteTimeUtc($config) -ne $before) { throw 'Already-correct home was rewritten.' }
  function Refuse([string]$ManifestText, [string]$ConfigText) {
    [IO.File]::WriteAllText($config, $ConfigText, $utf8)
    [IO.File]::WriteAllText($manifest, $ManifestText, $utf8)
    $refused = $false
    try { [PortableRuntime]::Relocate($root) }
    catch { $refused = $true }
    if (-not $refused -or [IO.File]::ReadAllText($config) -cne $ConfigText) {
      throw 'Invalid relocation was accepted or changed the original config.'
    }
  }
  Refuse $pin ($initial + "HOME = $old`r`n")
  Refuse $pin ($initial.Replace($old,".tools/python/$request"))
  Refuse $pin ($initial.Replace($old,"X:/other/../.tools/python/$request"))
  Refuse $pin ($initial.Replace($old,"X:/other/.tools/python/wrong"))
  Refuse $pin ($initial.Replace('false','true'))
  Refuse $pin ($initial.Replace('3.13.16','3.13.5'))
  Refuse ($pin + '{}') $initial
  Refuse ($pin.Replace($request,'../aaa')) $initial
  Refuse ($pin.Replace('windows-x86_64','windows-arm64')) $initial
  [IO.File]::Move((Join-Path $runtime 'python.exe'), (Join-Path $runtime 'not-python'))
  Refuse $pin $initial
  Write-Host 'PASS: relocation, unchanged retry, ten refusals. No interpreter or UI launched.'
} finally {
  [IO.Directory]::Delete($fixture, $true)
}
