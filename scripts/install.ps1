# Editroom for Windows: one-time setup.
# Right-click > Run with PowerShell, or:  powershell -ExecutionPolicy Bypass -File scripts\install.ps1
# Options:  -NoAI  (skip Whisper/SigLIP; Magic still works with your LLM)   -Cuda cu128  (PyTorch CUDA build)

param(
    [switch]$NoAI,
    [string]$Cuda = "cu128"
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root
Write-Host "Editroom setup in $Root" -ForegroundColor Cyan

# 1. Python 3.11-3.13
$py = $null
foreach ($v in @("3.12", "3.11", "3.13")) {
    try { & py "-$v" -c "import sys" 2>$null; if ($LASTEXITCODE -eq 0) { $py = @("py", "-$v"); break } } catch {}
}
if (-not $py) {
    Write-Host "Python 3.11-3.13 not found. Installing Python 3.12 with winget..." -ForegroundColor Yellow
    winget install -e --id Python.Python.3.12 --accept-package-agreements --accept-source-agreements
    $py = @("py", "-3.12")
}
if (-not (Test-Path ".venv")) {
    & $py[0] $py[1] -m venv .venv
}
$venvPy = Join-Path $Root ".venv\Scripts\python.exe"
& $venvPy -m pip install --upgrade pip wheel
& $venvPy -m pip install -r requirements.txt

# 2. FFmpeg with NVENC/NVDEC (BtbN's GPL build), into .\bin
if (-not (Test-Path "bin\ffmpeg.exe")) {
    Write-Host "Downloading FFmpeg (with NVIDIA encode/decode)..." -ForegroundColor Cyan
    New-Item -ItemType Directory -Force -Path bin | Out-Null
    $zip = Join-Path $env:TEMP "ffmpeg-editroom.zip"
    $url = "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip"
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
    $tmp = Join-Path $env:TEMP "ffmpeg-editroom"
    if (Test-Path $tmp) { Remove-Item -Recurse -Force $tmp }
    Expand-Archive $zip -DestinationPath $tmp
    Get-ChildItem $tmp -Recurse -Include ffmpeg.exe, ffprobe.exe | Copy-Item -Destination bin -Force
    Remove-Item $zip, $tmp -Recurse -Force
}

# 3. The GPU and the local AI
$gpu = $null
try { $gpu = (& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null | Select-Object -First 1) } catch {}
if ($gpu) { Write-Host "NVIDIA GPU: $gpu" -ForegroundColor Green } else { Write-Host "No NVIDIA GPU found (nvidia-smi). AI will run on the CPU." -ForegroundColor Yellow }

if (-not $NoAI) {
    if ($gpu) {
        Write-Host "Installing PyTorch with CUDA ($Cuda)..." -ForegroundColor Cyan
        & $venvPy -m pip install torch torchvision --index-url "https://download.pytorch.org/whl/$Cuda"
    } else {
        & $venvPy -m pip install torch torchvision
    }
    & $venvPy -m pip install -r requirements-ai.txt
}

# 4. A shortcut on the desktop
$lnk = Join-Path ([Environment]::GetFolderPath("Desktop")) "Editroom.lnk"
$ws = New-Object -ComObject WScript.Shell
$s = $ws.CreateShortcut($lnk)
$s.TargetPath = Join-Path $Root "scripts\run-native.bat"
$s.WorkingDirectory = $Root
$s.IconLocation = "$env:SystemRoot\System32\imageres.dll,186"
$s.Save()

& $venvPy -c "from server import tools; import json; print(json.dumps(tools.system_info(), indent=2))"
Write-Host ""
Write-Host "Done. Start Editroom from the desktop shortcut (or scripts\run-native.bat)." -ForegroundColor Green
Write-Host "Magic finds Ollama on this PC by itself and downloads its models; or set another machine in Settings." -ForegroundColor Green
