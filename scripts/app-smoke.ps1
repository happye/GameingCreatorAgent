param(
  [Parameter(Mandatory=$true)][string]$AppRoot,
  [ValidateRange(1, 600000)][int]$TimeoutMilliseconds = 120000
)
# Invoked inside the build/install transaction. Do not let inherited pipe handles
# keep a failed launch alive after the requested readiness deadline.
$ErrorActionPreference = 'Stop'
$exe = Join-Path $AppRoot 'desktop/bin/GamingCreator.exe'
$info = New-Object System.Diagnostics.ProcessStartInfo $exe, '--smoke'
$info.WorkingDirectory = $AppRoot
$info.UseShellExecute = $false
$info.RedirectStandardOutput = $true
$info.RedirectStandardError = $true
$info.EnvironmentVariables.Remove('PYTHONPATH')
$clock = [Diagnostics.Stopwatch]::StartNew()
$process = [System.Diagnostics.Process]::Start($info)
try {
  $stdout = $process.StandardOutput.ReadToEndAsync()
  $stderr = $process.StandardError.ReadToEndAsync()
  if (-not $process.WaitForExit($TimeoutMilliseconds)) {
    if (-not $process.HasExited) {
      $process.Kill()
      if (-not $process.WaitForExit(5000)) { throw 'App smoke test timed out; launcher is still running.' }
    }
    throw 'App smoke test timed out.'
  }
  $remaining = [Math]::Max(0, [int]($TimeoutMilliseconds - $clock.ElapsedMilliseconds))
  if (-not [Threading.Tasks.Task]::WaitAll([Threading.Tasks.Task[]]@($stdout, $stderr), $remaining)) {
    throw 'App smoke test timed out waiting for launcher output.'
  }
  $ready = [regex]::Match($stdout.Result, '(?m)^READY http://127\.0\.0\.1:([1-9]\d{0,4})/studio\r?$')
  if ($process.ExitCode -ne 0 -or -not $ready.Success -or [int]$ready.Groups[1].Value -gt 65535) {
    throw "App smoke test failed (exit $($process.ExitCode)): $($stdout.Result) $($stderr.Result)"
  }
  Write-Host ("Smoke " + $ready.Value.Trim())
} finally {
  $process.Dispose()
}
