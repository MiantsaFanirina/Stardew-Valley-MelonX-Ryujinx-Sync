# Build SwitchSync.exe for every Windows architecture, then make the installers.
#
#   powershell -ExecutionPolicy Bypass -File .\build.ps1
#
# Outputs:
#   dist\x64\SwitchSync.exe       64-bit Intel/AMD
#   dist\x86\SwitchSync.exe       32-bit Intel/AMD
#   installer\output\SwitchSync-Setup-x64.exe
#   installer\output\SwitchSync-Setup-x86.exe
#   installer\output\SwitchSync-Setup-ARM64.exe   (runs the x64 exe under Windows 11 emulation)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $root

$python64 = (Get-Command python).Source
$python32 = Join-Path $env:LOCALAPPDATA "Programs\Python\Python312-32\python.exe"
$iscc = Join-Path $env:LOCALAPPDATA "Programs\Inno Setup 6\ISCC.exe"
$icon = Join-Path $root "assets\switchsync.ico"

if (-not (Test-Path -LiteralPath $python32)) {
    throw "32-bit Python was not found at $python32. Install Python 3.12 (32-bit) there first."
}
if (-not (Test-Path -LiteralPath $iscc)) {
    throw "Inno Setup was not found at $iscc. Install it with: winget install JRSoftware.InnoSetup"
}

function Build-Exe([string]$python, [string]$arch) {
    Write-Host "Building $arch executable..."
    & $python -m PyInstaller `
        --noconfirm --clean --onefile --windowed `
        --uac-admin `
        --version-file "$root\assets\SwitchSync-version-file.txt" `
        --name SwitchSync `
        --icon $icon `
        --add-data "$icon;." `
        --add-data "$root\assets\switchsync.png;." `
        --add-data "$root\assets\fonts\lucide.ttf;." `
        --hidden-import pystray `
        --hidden-import PIL `
        --hidden-import PIL.ImageTk `
        --hidden-import PIL.ImageOps `
        --hidden-import PIL.ImageDraw `
        --hidden-import webview `
        --hidden-import webview.platforms.edgechromium `
        --hidden-import clr_loader `
        --hidden-import pythonnet `
        --add-data "$root\webui\frontend\dist;webui\frontend\dist" `
        --distpath "dist\$arch" `
        --workpath "build\$arch" `
        --specpath "build\$arch" `
        "run_sync.py"
    if ($LASTEXITCODE -ne 0) {
        throw "PyInstaller failed for $arch."
    }
}

function Build-Setup([string]$payload, [string]$name, [string]$allowed, [string]$installMode) {
    Write-Host "Building $name installer..."
    & $iscc `
        "/DMyPayload=$payload" `
        "/DOutputName=$name" `
        "/DArchAllowed=$allowed" `
        "/DArchInstallMode=$installMode" `
        "/DAppVersion=1.1.0" `
        "installer\SwitchSync.iss"
    if ($LASTEXITCODE -ne 0) {
        throw "Inno Setup failed for $name."
    }
}

New-Item -ItemType Directory -Force -Path "dist", "installer\output" | Out-Null

Build-Exe $python64 "x64"
Build-Exe $python32 "x86"

Build-Setup "..\dist\x64\SwitchSync.exe" "SwitchSync-Setup-x64" "x64compatible" "x64compatible"
Build-Setup "..\dist\x86\SwitchSync.exe" "SwitchSync-Setup-x86" "x86compatible" ""
Build-Setup "..\dist\x64\SwitchSync.exe" "SwitchSync-Setup-ARM64" "arm64" "arm64"

Write-Host ""
Write-Host "Done. Installers are in installer\output:"
Get-ChildItem "installer\output\SwitchSync-Setup-*.exe" |
    Select-Object Name, @{Name = "SizeMB"; Expression = { [math]::Round($_.Length / 1MB, 1) } }

exit 0
