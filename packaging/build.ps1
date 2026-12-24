# Builds dist\OneBooth\OneBooth.exe with PyInstaller, then the installer
# dist\OneBooth-Setup-<version>.exe with Inno Setup (if it is installed).
#
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1
#
# Uses its own virtual environment (.build-venv) so only the app's
# dependencies end up in the bundle.

param(
    [string]$Version = "1.0.0",
    [string]$Python = "python"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

$Venv = Join-Path $Root ".build-venv"
$VenvPython = Join-Path $Venv "Scripts\python.exe"

if (-not (Test-Path $VenvPython)) {
    Write-Host "Creating build environment in $Venv"
    & $Python -m venv $Venv
    if ($LASTEXITCODE -ne 0) { throw "Could not create the virtual environment" }
}

Write-Host "Installing dependencies"
& $VenvPython -m pip install --upgrade pip --quiet
& $VenvPython -m pip install -r requirements.txt pyinstaller --quiet
if ($LASTEXITCODE -ne 0) { throw "pip install failed" }

Write-Host "Running PyInstaller"
& $VenvPython -m PyInstaller packaging\OneBooth.spec --noconfirm --clean --distpath dist --workpath build
if ($LASTEXITCODE -ne 0) { throw "PyInstaller failed" }

$Iscc = @(
    (Get-Command iscc.exe -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source),
    "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
    "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
    "$env:ProgramFiles\Inno Setup 6\ISCC.exe"
) | Where-Object { $_ -and (Test-Path $_) } | Select-Object -First 1

if (-not $Iscc) {
    Write-Warning "Inno Setup 6 not found, so no installer was built. Install it (winget install JRSoftware.InnoSetup) and run this script again. The app itself is in dist\OneBooth."
    exit 0
}

Write-Host "Building installer with $Iscc"
& $Iscc "/DAppVersion=$Version" packaging\OneBooth.iss
if ($LASTEXITCODE -ne 0) { throw "Inno Setup failed" }

Write-Host ""
Write-Host "Done: dist\OneBooth-Setup-$Version.exe"
