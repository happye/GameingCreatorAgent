# Public Windows CI only. No installer, browser download, or Edge fallback.
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -cne 'true' -or $env:RUNNER_OS -cne 'Windows' -or $env:OS -cne 'Windows_NT' -or
    $env:GITHUB_EVENT_NAME -cne 'push' -or $env:GITHUB_REF -cne 'refs/heads/main' -or $PSVersionTable.PSVersion.Major -lt 7) {
  throw 'This check is for the Windows main-push job under PowerShell 7 only.'
}
$root = Split-Path -Parent $PSScriptRoot
$bin = Join-Path $root 'desktop/bin'
$pin = Get-Content -LiteralPath (Join-Path $root 'docs/references/webview2-sdk.json') -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($name in 'Microsoft.Web.WebView2.Core.dll','Microsoft.Web.WebView2.WinForms.dll','WebView2Loader.dll') {
  $sha = (Get-FileHash -LiteralPath (Join-Path $bin $name) -Algorithm SHA256).Hash.ToLowerInvariant()
  if ($sha -cne $pin.files.$name) { throw "Unverified WebView2 dependency: $name" }
}
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework64/v4.0.30319/csc.exe'
$probe = Join-Path $bin 'StudioWebViewCheck.exe'
$sources = @(
  (Join-Path $root 'desktop/host/GamingCreatorHost.cs')
  (Join-Path $root 'desktop/host/PortableRuntime.cs')
  (Join-Path $PSScriptRoot 'StudioWebViewCheck.cs')
)
& $compiler /nologo /target:exe /platform:x64 /codepage:65001 /main:StudioWebViewCheck "/out:$probe" `
  /reference:System.Windows.Forms.dll /reference:System.Drawing.dll /reference:System.Runtime.Serialization.dll `
  "/reference:$(Join-Path $bin 'Microsoft.Web.WebView2.Core.dll')" "/reference:$(Join-Path $bin 'Microsoft.Web.WebView2.WinForms.dll')" $sources
if ($LASTEXITCODE -ne 0) { throw 'Cannot compile the CI-only embedded WebView2 check.' }

$info = [Diagnostics.ProcessStartInfo]::new($probe)
$info.UseShellExecute = $false
$info.WorkingDirectory = $root
foreach ($key in 'DEEPSEEK_API_KEY','DASHSCOPE_API_KEY','PYTHONPATH') { $info.Environment.Remove($key) | Out-Null }
$info.Environment['NO_PROXY'] = '127.0.0.1'
$process = [Diagnostics.Process]::Start($info)
try {
  if (-not $process.WaitForExit(90000)) {
    if (-not $process.HasExited) { $process.Kill($true) }
    throw 'WEBVIEW2_NOT_VERIFIED: embedded control did not finish within 90 s.'
  }
  if ($process.ExitCode -ne 0) { throw 'WEBVIEW2_NOT_VERIFIED: runtime or UI check failed.' }
} finally {
  $process.Dispose()
}
