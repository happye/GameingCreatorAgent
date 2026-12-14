param(
  [string]$Source = '',
  [string]$Destination = '',
  [switch]$Uninstall,
  [switch]$Smoke,
  [switch]$StartMenuShortcut,
  [string]$ShortcutDirectory = '',
  [ValidateRange(1, 600000)][int]$SmokeTimeoutMilliseconds = 120000
)
# Installs, upgrades or uninstalls the portable app built by build-app.ps1, per user, with no
# registry or system change. A Start Menu shortcut is created only when -StartMenuShortcut is
# passed. Only the program parts are replaced or removed; the
# user's data in the same folder (.cache with creations, ledgers and logs, projects, outputs)
# is never touched. An upgrade stages the new copy next to the old one and swaps it in,
# restoring the previous program parts if any step fails.
$ErrorActionPreference = 'Stop'

function Show-LicenseVisibility([string]$AppRoot) {
  $py = Join-Path $AppRoot '.venv/Scripts/python.exe'
  $script = Join-Path $AppRoot 'scripts/license_visibility.py'
  if (-not (Test-Path -LiteralPath $py)) { $py = Join-Path $repositoryRoot '.venv/Scripts/python.exe' }
  if (-not (Test-Path -LiteralPath $script)) { $script = Join-Path $PSScriptRoot 'license_visibility.py' }
  & $py -B $script --root $AppRoot
  if ($LASTEXITCODE -ne 0) { throw "license_visibility.py failed with $LASTEXITCODE" }
}
$repositoryRoot = Split-Path -Parent $PSScriptRoot
$marker = '.gamingcreator-app.json'
if (-not $Source) {
  $Source = if (Test-Path -LiteralPath (Join-Path $repositoryRoot $marker) -PathType Leaf) {
    $repositoryRoot
  } else {
    Join-Path $repositoryRoot 'dist/GamingCreator'
  }
}
if (-not $Destination) { $Destination = Join-Path $env:LOCALAPPDATA 'Programs/GamingCreator' }
# Relative paths mean the PowerShell location, not the process directory.
function Resolve-UserPath([string]$Path) {
  [IO.Path]::GetFullPath($ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($Path))
}
function Assert-DirectPath([string]$Path, [string[]]$AliasDrives) {
  if ($AliasDrives -contains [IO.Path]::GetPathRoot($Path).TrimEnd('\')) {
    throw 'Use the original path instead of a substituted drive; nothing was changed.'
  }
  while ($Path) {
    $item = Get-Item -LiteralPath $Path -Force -ErrorAction SilentlyContinue
    if ($item -and ($item.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
      throw 'Use a source and destination without junctions or symbolic links; nothing was changed.'
    }
    $Path = [IO.Path]::GetDirectoryName($Path)
  }
}
$Source = Resolve-UserPath $Source
$Destination = Resolve-UserPath $Destination
$programParts = @('toolchain.json', 'scripts', '.tools', '.venv', 'desktop', 'docs', 'models', 'licenses', $marker)
$receiptName = '.gamingcreator-install.json'
# Left by an uninstall that kept user data, so the same folder can be installed into again.
$dataMarker = '.gamingcreator-data.json'
$shortcutFileName = 'GamingCreator.lnk'

function Get-ShortcutDirectory {
  if ($ShortcutDirectory) { return Resolve-UserPath $ShortcutDirectory }
  return [IO.Path]::GetFullPath((Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs'))
}

function Read-InstallReceipt([string]$Folder) {
  $path = Join-Path $Folder $receiptName
  if (-not (Test-Path -LiteralPath $path)) { return $null }
  return (Get-Content -Raw -Encoding UTF8 -LiteralPath $path | ConvertFrom-Json)
}

function New-StartMenuShortcut([string]$AppRoot, [string]$LinkPath) {
  $target = Join-Path $AppRoot 'desktop\bin\GamingCreator.exe'
  if (-not (Test-Path -LiteralPath $target)) { throw "Launcher missing at $target; shortcut not created." }
  $dir = Split-Path -Parent $LinkPath
  New-Item -ItemType Directory -Force -Path $dir | Out-Null
  $shell = New-Object -ComObject WScript.Shell
  $shortcut = $shell.CreateShortcut($LinkPath)
  $shortcut.TargetPath = $target
  $shortcut.WorkingDirectory = (Split-Path -Parent $target)
  $shortcut.Description = 'Gaming Creator'
  $shortcut.Save()
  return [IO.Path]::GetFullPath($LinkPath)
}

function Remove-RecordedShortcut([string]$LinkPath) {
  if (-not $LinkPath) { return }
  $full = [IO.Path]::GetFullPath($LinkPath)
  if (-not (Test-Path -LiteralPath $full)) { return }
  # Only remove the exact recorded GamingCreator.lnk we created.
  if ([IO.Path]::GetFileName($full) -ne $shortcutFileName) { return }
  Remove-Item -LiteralPath $full -Force
}


function Read-Marker([string]$Folder) {
  $path = Join-Path $Folder $marker
  if (-not (Test-Path -LiteralPath $path)) { return $null }
  $value = Get-Content -Raw -Encoding UTF8 -LiteralPath $path | ConvertFrom-Json
  if ($value.schemaVersion -ne 'gamingcreator-app-v1') { throw "$path is not a Gaming Creator app marker." }
  return $value
}

function Assert-NotRunning([string]$Folder) {
  $prefix = $Folder.TrimEnd('\') + '\'
  $running = @(Get-Process -ErrorAction SilentlyContinue | Where-Object {
    $path = $null
    try { $path = $_.Path } catch { }
    $path -and $path.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase)
  })
  if ($running.Count) {
    throw "The app in $Folder is running ($(($running | ForEach-Object Name) -join ', ')); close it first. Nothing was changed."
  }
}

# A plain rename on one volume: it either fully happens or not at all (Move-Item can fall back
# to a partial copy when a file inside is in use).
function Move-Entry([string]$From, [string]$To) {
  if (Test-Path -LiteralPath $From -PathType Container) { [IO.Directory]::Move($From, $To) } else { [IO.File]::Move($From, $To) }
}

function User-Entries([string]$Folder) {
  @(Get-ChildItem -LiteralPath $Folder -Force | Where-Object { $programParts -notcontains $_.Name -and $_.Name -notin @($receiptName, $dataMarker) } |
    ForEach-Object Name)
}

$installed = $null
if (Test-Path -LiteralPath $Destination) {
  $installed = Read-Marker $Destination
  $keptData = Test-Path -LiteralPath (Join-Path $Destination $dataMarker)
  if (-not $installed -and -not $keptData -and @(Get-ChildItem -LiteralPath $Destination -Force).Count) {
    throw "$Destination is not empty and holds no Gaming Creator app; nothing was changed."
  }
}

if ($Uninstall) {
  if (-not $installed) { throw "No Gaming Creator app is installed in $Destination." }
  Assert-NotRunning $Destination
  $priorReceipt = Read-InstallReceipt $Destination
  $recordedShortcut = $null
  if ($priorReceipt -and $priorReceipt.PSObject.Properties.Name -contains 'startMenuShortcut' -and $priorReceipt.startMenuShortcut) {
    $recordedShortcut = [string]$priorReceipt.startMenuShortcut
  }
  # Rename every program part aside first, so a file in use stops the uninstall cleanly.
  $trash = Join-Path (Split-Path -Parent $Destination) ((Split-Path -Leaf $Destination) + '.uninstall-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
  New-Item -ItemType Directory -Path $trash | Out-Null
  $aside = New-Object System.Collections.Generic.List[string]
  try {
    foreach ($part in $programParts + $receiptName) {
      $path = Join-Path $Destination $part
      if (Test-Path -LiteralPath $path) { Move-Entry $path (Join-Path $trash $part); $aside.Add($part) }
    }
  } catch {
    foreach ($part in $aside) { Move-Entry (Join-Path $trash $part) (Join-Path $Destination $part) }
    Remove-Item -LiteralPath $trash -Recurse -Force
    throw
  }
  Remove-Item -LiteralPath $trash -Recurse -Force
  $kept = User-Entries $Destination
  if ($kept.Count) {
    $note = [ordered]@{ schemaVersion = 'gamingcreator-data-v1'; uninstalledAt = (Get-Date).ToUniversalTime().ToString('o'); kept = $kept }
    [IO.File]::WriteAllText((Join-Path $Destination $dataMarker), ($note | ConvertTo-Json), (New-Object System.Text.UTF8Encoding $false))
    Write-Host ("Uninstalled the program from {0}; your data was kept: {1}. Installing here again reuses it; delete the folder yourself when you no longer need it." -f $Destination, ($kept -join ', '))
  } else {
    Remove-Item -LiteralPath (Join-Path $Destination $dataMarker) -Force -ErrorAction SilentlyContinue
    Remove-Item -LiteralPath $Destination -Force
    Write-Host "Uninstalled the program; $Destination held no data and was removed."
  }
  Remove-RecordedShortcut $recordedShortcut
  return
}

$built = Read-Marker $Source
if (-not $built) { throw "$Source is not an app folder built by build-app.ps1 (no marker)." }
if ($built.incomplete) { throw "$Source is an unfinished build; run build-app.ps1 again first." }
foreach ($part in $programParts) {
  if (-not (Test-Path -LiteralPath (Join-Path $Source $part))) { throw "$Source is incomplete: $part is missing." }
}
$sourcePrefix = $Source.TrimEnd('\') + '\'
$destinationPrefix = $Destination.TrimEnd('\') + '\'
if ($sourcePrefix -eq $destinationPrefix) { throw 'Source and destination are the same folder.' }
if ($sourcePrefix.StartsWith($destinationPrefix, [StringComparison]::OrdinalIgnoreCase) -or
    $destinationPrefix.StartsWith($sourcePrefix, [StringComparison]::OrdinalIgnoreCase)) {
  throw 'Source and destination cannot be nested inside each other; nothing was changed.'
}
# A path alias can hide a nesting relationship from the comparison above.
$aliasDrives = @(foreach ($line in (& (Join-Path $env:SystemRoot 'System32/subst.exe'))) {
  if ($line -match '^([A-Z]:)\\:') { $Matches[1] }
})
Assert-DirectPath $Source $aliasDrives
Assert-DirectPath $Destination $aliasDrives
if ($installed) { Assert-NotRunning $Destination }
$parent = Split-Path -Parent $Destination
New-Item -ItemType Directory -Force -Path $parent | Out-Null
$needed = [long]$built.bytes + 256MB
$drive = New-Object IO.DriveInfo ([IO.Path]::GetPathRoot($Destination))
if ($drive.AvailableFreeSpace -lt $needed) {
  throw ("Not enough free space on {0}: {1:N0} MB needed, {2:N0} MB free. Nothing was changed." -f $drive.Name, ($needed / 1MB), ($drive.AvailableFreeSpace / 1MB))
}

$token = [guid]::NewGuid().ToString('N').Substring(0, 8)
$leaf = Split-Path -Leaf $Destination
$staging = Join-Path $parent ($leaf + '.install-' + $token)
$previous = Join-Path $parent ($leaf + '.previous-' + $token)
$created = -not (Test-Path -LiteralPath $Destination)
$moved = New-Object System.Collections.Generic.List[string]
$placed = New-Object System.Collections.Generic.List[string]
$succeeded = $false
try {
  # Stage on the same volume so the swap below is a set of quick renames.
  New-Item -ItemType Directory -Path $staging | Out-Null
  foreach ($part in $programParts) {
    $from = Join-Path $Source $part
    if (Test-Path -LiteralPath $from -PathType Container) {
      & robocopy $from (Join-Path $staging $part) /E /NFL /NDL /NJH /NJS /NP /R:1 /W:1 /XD __pycache__ | Out-Null
      if ($LASTEXITCODE -ge 8) { throw "Copy failed: $part (robocopy $LASTEXITCODE)" }
    } else {
      Copy-Item -LiteralPath $from -Destination (Join-Path $staging $part)
    }
  }
  $preservedShortcut = $null
  if ($installed) {
    $existingReceipt = Read-InstallReceipt $Destination
    if ($existingReceipt -and $existingReceipt.PSObject.Properties.Name -contains 'startMenuShortcut' -and $existingReceipt.startMenuShortcut) {
      $preservedShortcut = [string]$existingReceipt.startMenuShortcut
    }
  }
  New-Item -ItemType Directory -Force -Path $Destination | Out-Null
  New-Item -ItemType Directory -Path $previous | Out-Null
  foreach ($part in $programParts) {
    $current = Join-Path $Destination $part
    if (Test-Path -LiteralPath $current) {
      Move-Entry $current (Join-Path $previous $part)
      $moved.Add($part)
    }
    Move-Entry (Join-Path $staging $part) $current
    $placed.Add($part)
  }
  # After the swap, point the venv at this destination's bundled interpreter (not the build folder).
  $manifest = Get-Content -Raw -Encoding UTF8 (Join-Path $Destination 'toolchain.json') | ConvertFrom-Json
  $runtime = Join-Path $Destination ('.tools/python/' + $manifest.python.request)
  if (-not (Test-Path -LiteralPath $runtime)) { throw "Installed runtime missing at $runtime" }
  $config = Join-Path $Destination '.venv/pyvenv.cfg'
  $lines = Get-Content -Encoding UTF8 $config | ForEach-Object {
    if ($_ -match '^home\s*=') { "home = $runtime" }
    elseif ($_ -match '^(executable|command)\s*=') { $null }
    else { $_ }
  }
  [IO.File]::WriteAllLines($config, [string[]]@($lines | Where-Object { $null -ne $_ }), (New-Object System.Text.UTF8Encoding $false))

  # Do not replace the previous receipt or touch shortcuts until the copy starts.
  Show-LicenseVisibility $Destination
  if ($Smoke) {
    & (Join-Path $PSScriptRoot 'app-smoke.ps1') -AppRoot $Destination -TimeoutMilliseconds $SmokeTimeoutMilliseconds
  }
  $shortcutPath = $preservedShortcut
  if ($StartMenuShortcut) {
    $shortcutPath = Join-Path (Get-ShortcutDirectory) $shortcutFileName
  }
  $receipt = [ordered]@{
    schemaVersion = 'gamingcreator-install-v1'
    installedAt = (Get-Date).ToUniversalTime().ToString('o')
    source = $Source
    builtAt = $built.builtAt
    version = $built.version
    commit = $built.commit
    upgradedFrom = if ($installed) { [ordered]@{ builtAt = $installed.builtAt; version = $installed.version; commit = $installed.commit } } else { $null }
    smokePassed = [bool]$Smoke
    startMenuShortcut = $shortcutPath
  }
  $stagedReceipt = Join-Path $staging $receiptName
  $currentReceipt = Join-Path $Destination $receiptName
  [IO.File]::WriteAllText($stagedReceipt, ($receipt | ConvertTo-Json -Depth 4), (New-Object System.Text.UTF8Encoding $false))
  if (Test-Path -LiteralPath $currentReceipt) {
    Move-Entry $currentReceipt (Join-Path $previous $receiptName)
    $moved.Add($receiptName)
  }
  Move-Entry $stagedReceipt $currentReceipt
  $placed.Add($receiptName)
  if ($StartMenuShortcut) {
    $null = New-StartMenuShortcut $Destination $shortcutPath
  }
  Remove-Item -LiteralPath (Join-Path $Destination $dataMarker) -Force -ErrorAction SilentlyContinue
  $succeeded = $true
} catch {
  # Put the previous program back exactly as it was; the user's data was never moved.
  foreach ($part in $placed) { Remove-Item -LiteralPath (Join-Path $Destination $part) -Recurse -Force -ErrorAction SilentlyContinue }
  foreach ($part in $moved) {
    try { Move-Entry (Join-Path $previous $part) (Join-Path $Destination $part) } catch { Write-Warning "Could not restore $part; it is kept in $previous." }
  }
  # The launcher may already have created a log or the user may have added data.
  # Never recursively remove an install root, even on a failed first launch.
  if (-not $installed -and (Test-Path -LiteralPath $Destination)) {
    if (-not @(Get-ChildItem -LiteralPath $Destination -Force).Count) {
      if ($created) { [IO.Directory]::Delete($Destination, $false) }
    } elseif (-not (Test-Path -LiteralPath (Join-Path $Destination $dataMarker))) {
      $note = @{ schemaVersion = 'gamingcreator-data-v1'; kept = @(User-Entries $Destination) }
      [IO.File]::WriteAllText((Join-Path $Destination $dataMarker), ($note | ConvertTo-Json), (New-Object System.Text.UTF8Encoding $false))
    }
  }
  throw
} finally {
  if (Test-Path -LiteralPath $staging) { Remove-Item -LiteralPath $staging -Recurse -Force -ErrorAction SilentlyContinue }
  # After a failed rollback the old program stays in the .previous folder rather than being lost.
  $empty = (Test-Path -LiteralPath $previous) -and -not @(Get-ChildItem -LiteralPath $previous -Force).Count
  if ($succeeded -or $empty) { Remove-Item -LiteralPath $previous -Recurse -Force -ErrorAction SilentlyContinue }
}
$verb = if ($installed) { 'Upgraded' } else { 'Installed' }
Write-Host ("{0} Gaming Creator in {1}. Start it with {2}" -f $verb, $Destination, (Join-Path $Destination 'desktop\bin\GamingCreator.exe'))
if ($StartMenuShortcut) {
  Write-Host ("Start Menu shortcut: {0}" -f (Join-Path (Get-ShortcutDirectory) $shortcutFileName))
}
