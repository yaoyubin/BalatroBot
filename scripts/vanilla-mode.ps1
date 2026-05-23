# scripts/vanilla-mode.ps1
# Disable Lovely/Steamodded/balatrobot by renaming version.dll out of the way.
# Usage:  pwsh -File scripts/vanilla-mode.ps1
# Configure: set $env:BALATROBOT_BALATRO_PATH (preferred — also used by `uvx balatrobot serve`).
#            $env:BALATRO_DIR is kept as a fallback for backward compatibility.

$ErrorActionPreference = "Stop"

$BalatroDir = if ($env:BALATROBOT_BALATRO_PATH) { $env:BALATROBOT_BALATRO_PATH } `
    elseif ($env:BALATRO_DIR) { $env:BALATRO_DIR } `
    else { "C:\Program Files (x86)\Steam\steamapps\common\Balatro" }

$Dll = Join-Path $BalatroDir "version.dll"
$Bak = Join-Path $BalatroDir "version.dll.bak"

if (-not (Test-Path $BalatroDir)) {
    Write-Error "Balatro directory not found: $BalatroDir`nSet `$env:BALATRO_DIR to override."
    exit 1
}

if (-not (Test-Path $Dll)) {
    Write-Host "Already in VANILLA mode (no version.dll). No change."
    exit 0
}

# Move existing .bak aside if present so we don't clobber it.
if (Test-Path $Bak) {
    Remove-Item -Path $Bak -Force
}

Rename-Item -Path $Dll -NewName "version.dll.bak"
Write-Host "VANILLA mode ON. Achievements restored on next Balatro launch."
