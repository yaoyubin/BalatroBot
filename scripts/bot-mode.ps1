# scripts/bot-mode.ps1
# Enable Lovely/Steamodded/balatrobot mods by restoring version.dll.
# Usage:  pwsh -File scripts/bot-mode.ps1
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

if (Test-Path $Dll) {
    Write-Host "Already in BOT mode (version.dll present). No change."
    exit 0
}

if (-not (Test-Path $Bak)) {
    Write-Error @"
Neither version.dll nor version.dll.bak found in $BalatroDir.
Did you install Lovely Injector? Place version.dll next to Balatro.exe first.
"@
    exit 1
}

Rename-Item -Path $Bak -NewName "version.dll"
Write-Host "BOT mode ON. Mods will load on next Balatro launch."
