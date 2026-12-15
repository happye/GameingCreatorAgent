# Public CI: verify headless desktop host startup against the real Studio loopback.
# Only pinned public dependencies are downloaded. Do not use this as release/J3 evidence.
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -cne 'true' -or $env:RUNNER_OS -cne 'Windows' -or $env:OS -cne 'Windows_NT' -or
    $env:GITHUB_EVENT_NAME -cne 'push' -or $env:GITHUB_REF -cne 'refs/heads/main') {
  throw 'For the Windows GitHub Actions main-push job only. This is not an installation command.'
}
$root = Split-Path -Parent $PSScriptRoot
$pin = Get-Content -LiteralPath (Join-Path $root 'docs/references/webview2-sdk.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($pin.version -cnotmatch '^[0-9]+(\.[0-9]+){3}$' -or
    $pin.localDirectory -cne ".tools/webview2/$($pin.version)/files" -or
    $pin.files.PSObject.Properties.Name.Where({ $_ -notin @('Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.WinForms.dll','WebView2Loader.dll','LICENSE.txt') }).Count) {
  throw 'Unexpected WebView2 SDK layout.'
}
$sdk = Join-Path $root $pin.localDirectory
$staging = Join-Path ([IO.Path]::GetTempPath()) ('gamingcreator-host-' + [guid]::NewGuid().ToString('N'))
New-Item -Path $staging -ItemType Directory | Out-Null
try {
  if ($pin.source -cne "https://api.nuget.org/v3-flatcontainer/microsoft.web.webview2/$($pin.version)/microsoft.web.webview2.$($pin.version).nupkg") {
    throw 'Unexpected Microsoft WebView2 download origin.'
  }
  $archive = Join-Path $staging 'sdk.zip'
  & curl.exe --fail --location --proto '=https' --proto-redir '=https' --connect-timeout 10 --max-time 120 --output $archive $pin.source
  if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant() -cne $pin.nupkgSha256) {
    throw 'WebView2 SDK download failed or its pinned SHA-256 differs.'
  }
  $expanded = Join-Path $staging 'expanded'
  Expand-Archive -LiteralPath $archive -DestinationPath $expanded
  New-Item -Path $sdk -ItemType Directory -Force | Out-Null
  foreach ($expected in $pin.files.PSObject.Properties) {
    $candidate = @(Get-ChildItem -LiteralPath $expanded -File -Recurse | Where-Object {
      $_.Name -ceq $expected.Name -and (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant() -ceq $expected.Value
    } | Select-Object -First 1)
    if ($candidate.Count -ne 1) { throw "No hash-pinned WebView2 SDK entry: $($expected.Name)." }
    Copy-Item -LiteralPath $candidate[0].FullName -Destination (Join-Path $sdk $expected.Name)
  }
  & (Join-Path $PSScriptRoot 'setup-env.ps1')
  # Build under Windows PowerShell to use the same .NET Framework path as local packaging.
  & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $PSScriptRoot 'build-desktop.ps1') -Smoke -SmokeTimeoutMilliseconds 90000
  if ($LASTEXITCODE -ne 0) { throw 'Desktop build or Studio loopback smoke failed.' }
} finally {
  Remove-Item -LiteralPath $staging -Recurse -Force
}
