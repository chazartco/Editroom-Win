# Starts Editroom in Docker on Windows and opens it in an app window.
#   .\start.ps1                       footage from your Videos folder, GPU and Ollama found by themselves
#   .\start.ps1 -Media D:\Footage     another footage folder (remembered for next time)
#   .\start.ps1 -Ollama http://spark.local:11434   use a model server on another machine (e.g. a DGX Spark)
#   .\start.ps1 -NoGpu                run on the CPU      -Rebuild   rebuild the image after an update
#   .\start.ps1 -Lan                  open it to other machines on your network (no login, so trusted networks only)
param(
    [string]$Media,
    [string]$Exports,
    [int]$Port = 0,
    [string]$Ollama,
    [switch]$NoGpu,
    [switch]$Rebuild,
    [switch]$Lan
)
# Native tools report through exit codes, checked below (Windows PowerShell 5.1 treats their stderr as errors under "Stop").
$ErrorActionPreference = "Continue"
Set-Location $PSScriptRoot

function Read-Env {
    $h = @{}
    if (Test-Path .env) { Get-Content .env -Encoding UTF8 | Where-Object { $_ -match '^\s*([A-Z_]+)=(.*)$' } | ForEach-Object { $h[$Matches[1]] = $Matches[2] } }
    return $h
}
function Save-Env($h) {
    # UTF-8 without a BOM, so folder names with accents survive and docker compose reads the first line.
    $lines = $h.GetEnumerator() | Sort-Object Name | ForEach-Object { "$($_.Name)=$($_.Value)" }
    [IO.File]::WriteAllLines((Join-Path $PSScriptRoot ".env"), [string[]]$lines, (New-Object Text.UTF8Encoding($false)))
}
$envs = Read-Env

# 1. Docker
docker version --format '{{.Server.Version}}' *> $null
if ($LASTEXITCODE -ne 0) {
    $dd = "$env:ProgramFiles\Docker\Docker\Docker Desktop.exe"
    if (-not (Test-Path $dd)) {
        Write-Host "Docker Desktop isn't installed. Install it (winget install -e --id Docker.DockerDesktop), restart, then run this again." -ForegroundColor Yellow
        exit 1
    }
    Write-Host "Starting Docker Desktop..." -ForegroundColor Cyan
    Start-Process $dd
    for ($i = 0; $i -lt 60; $i++) { Start-Sleep 3; docker version *> $null; if ($LASTEXITCODE -eq 0) { break } }
    if ($LASTEXITCODE -ne 0) { Write-Host "Docker didn't start. Open Docker Desktop, then run this again." -ForegroundColor Yellow; exit 1 }
}

# 2. Folders and port (remembered in .env, which docker compose reads too)
if ($Media) {
    if (-not (Test-Path $Media)) { Write-Host "No folder at $Media" -ForegroundColor Red; exit 1 }
    $envs["MEDIA"] = (Resolve-Path $Media).Path
}
if (-not $envs["MEDIA"]) { $envs["MEDIA"] = [Environment]::GetFolderPath("MyVideos") }
if ($Exports) { New-Item -ItemType Directory -Force $Exports | Out-Null; $envs["EXPORTS"] = (Resolve-Path $Exports).Path }
if (-not $envs["EXPORTS"]) { $envs["EXPORTS"] = Join-Path $PSScriptRoot "exports" }
if ($Port) { $envs["EDITROOM_PORT"] = "$Port" }
if (-not $envs["EDITROOM_PORT"]) { $envs["EDITROOM_PORT"] = "7860" }
$p = $envs["EDITROOM_PORT"]
if ($Lan) { $envs["EDITROOM_BIND"] = "0.0.0.0" } elseif (-not $envs["EDITROOM_BIND"]) { $envs["EDITROOM_BIND"] = "127.0.0.1" }

# 3. GPU
$gpu = $null
if (-not $NoGpu) { try { $gpu = (& nvidia-smi --query-gpu=name --format=csv,noheader 2>$null | Select-Object -First 1) } catch {} }
$files = @("docker-compose.yml")
if ($gpu) { $files += "docker/gpu.yml"; Write-Host "GPU: $gpu" -ForegroundColor Green } else { Write-Host "No NVIDIA GPU: running on the CPU." -ForegroundColor Yellow }

# 4. Ollama: another machine, the one already on this PC, or its own container
if ($Ollama) { $envs["EDITROOM_LLM_URL"] = $Ollama.TrimEnd("/") }
$llm = $envs["EDITROOM_LLM_URL"]
if ($llm -and $llm -ne "auto") {
    Write-Host "Model server: $llm" -ForegroundColor Green
} else {
    $envs["EDITROOM_LLM_URL"] = "auto"
    $have = $false
    try { Invoke-RestMethod -TimeoutSec 2 http://localhost:11434/api/version | Out-Null; $have = $true } catch {}
    $ours = (docker ps -a --filter "name=^editroom-ollama$" --format '{{.Names}}') -eq "editroom-ollama"
    if ($have -and -not $ours) {
        Write-Host "Using the Ollama already running on this PC." -ForegroundColor Green
    } else {
        Write-Host "Ollama runs in its own container (editroom-ollama)." -ForegroundColor Green
        $files += "docker/ollama.yml"
        if ($gpu) { $files += "docker/ollama-gpu.yml" }
    }
}
$envs["COMPOSE_FILE"] = ($files -join ";")
$envs["COMPOSE_PATH_SEPARATOR"] = ";"
Save-Env $envs
New-Item -ItemType Directory -Force $envs["EXPORTS"] | Out-Null

# 5. Up
Write-Host "Footage: $($envs['MEDIA'])   Exports: $($envs['EXPORTS'])" -ForegroundColor Cyan
Write-Host "Starting (the first build downloads a few GB; later starts take seconds)..." -ForegroundColor Cyan
$upArgs = @("compose", "up", "-d")
if ($Rebuild -or -not (docker images -q editroom:local)) { $upArgs += "--build" }
& docker @upArgs
if ($LASTEXITCODE -ne 0 -and $gpu) {
    Write-Host "Docker couldn't give the container the GPU (Docker Desktop needs the WSL 2 backend and a current NVIDIA driver). Starting on the CPU." -ForegroundColor Yellow
    $files = $files | Where-Object { $_ -notlike "*gpu.yml" }
    $envs["COMPOSE_FILE"] = ($files -join ";")
    Save-Env $envs
    & docker @upArgs
}
if ($LASTEXITCODE -ne 0) { Write-Host "Docker couldn't start Editroom. See the messages above." -ForegroundColor Red; exit 1 }

# 6. Wait, then open
$url = "http://localhost:$p/"
for ($i = 0; $i -lt 120; $i++) { try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "$($url)api/settings" | Out-Null; break } catch { Start-Sleep 2 } }
$edge = @("${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe", "$env:ProgramFiles\Microsoft\Edge\Application\msedge.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if ($edge) { Start-Process $edge "--app=$url --window-size=1600,1000" } else { Start-Process $url }
Write-Host "Editroom is at $url  (stop it with .\stop.ps1). It downloads its AI models in the background on first run; the badge at the top shows progress." -ForegroundColor Green
