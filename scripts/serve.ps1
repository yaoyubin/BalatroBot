# scripts/serve.ps1
# Wrapper around `uvx balatrobot serve` that injects the Balatro install
# paths upstream's CLI cannot auto-detect on non-default Steam libraries.
#
# Usage:
#     pwsh -File scripts/serve.ps1
#     pwsh -File scripts/serve.ps1 --port 12347   # extra flags pass through
#
# Configure: set $env:BALATROBOT_BALATRO_PATH to your Balatro game directory
# (the folder containing Balatro.exe and version.dll). Falls back to
# $env:BALATRO_DIR, then to the Steam Windows default.

$ErrorActionPreference = "Stop"

$BalatroDir = if ($env:BALATROBOT_BALATRO_PATH) { $env:BALATROBOT_BALATRO_PATH } `
    elseif ($env:BALATRO_DIR) { $env:BALATRO_DIR } `
    else { "C:\Program Files (x86)\Steam\steamapps\common\Balatro" }

$LovePath   = Join-Path $BalatroDir "Balatro.exe"
$LovelyPath = Join-Path $BalatroDir "version.dll"

if (-not (Test-Path $LovePath)) {
    Write-Error @"
Balatro.exe not found at: $LovePath
Set `$env:BALATROBOT_BALATRO_PATH to your game directory, e.g.:
    setx BALATROBOT_BALATRO_PATH "E:\Games\steamapps\common\Balatro"
(then open a new PowerShell)
"@
    exit 1
}

if (-not (Test-Path $LovelyPath)) {
    Write-Error @"
version.dll not found at: $LovelyPath
You're in VANILLA mode (or Lovely Injector isn't installed).
Run: pwsh -File scripts/bot-mode.ps1
"@
    exit 1
}

# All remaining args ($args) are forwarded to balatrobot serve.
& uvx balatrobot serve --love-path $LovePath --lovely-path $LovelyPath @args
