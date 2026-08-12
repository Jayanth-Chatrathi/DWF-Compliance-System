<#
.SYNOPSIS
    Setup script for the VLM (Visual Language Model) hybrid room detection stage.

.DESCRIPTION
    Downloads Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf from Hugging Face and documents
    the exact llama-server launch command. Does NOT compile llama.cpp — you must
    have llama-server.exe available on PATH or specify its path below.

    Recommended llama.cpp release (Windows, pre-built):
    https://github.com/ggml-org/llama.cpp/releases  (look for win-cuda-cu12.2.0-x64 or cpu-only build)

.NOTES
    Run from the repo root:
        powershell -ExecutionPolicy Bypass -File scripts/setup_vlm.ps1
#>

[CmdletBinding()]
param (
    [string]$ModelDir = "$PSScriptRoot\..\models",
    [string]$LlamaServer = "llama-server"  # override if not on PATH, e.g. "C:\tools\llama.cpp\llama-server.exe"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# ---------------------------------------------------------------------------
# Model configuration
# ---------------------------------------------------------------------------
$PRIMARY_MODEL   = "Qwen2.5-VL-3B-Instruct-Q4_K_M.gguf"
$PRIMARY_URL     = "https://huggingface.co/Qwen/Qwen2.5-VL-3B-Instruct-GGUF/resolve/main/qwen2_5-vl-3b-instruct-q4_k_m.gguf"
$FALLBACK_MODEL  = "smolvlm2-2.2b-instruct-q4_k_m.gguf"
$FALLBACK_URL    = "https://huggingface.co/HuggingFaceTB/SmolVLM2-2.2B-Instruct-GGUF/resolve/main/smolvlm2-2.2b-instruct-q4_k_m.gguf"

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
function Write-Header([string]$Text) {
    Write-Host ""
    Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Cyan
    Write-Host "  $Text" -ForegroundColor Cyan
    Write-Host "━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━" -ForegroundColor Cyan
    Write-Host ""
}

function Test-LlamaServer {
    try {
        $null = Get-Command $LlamaServer -ErrorAction Stop
        return $true
    }
    catch {
        return $false
    }
}

function Download-Model([string]$Url, [string]$Dest) {
    if (Test-Path $Dest) {
        Write-Host "  ✓  Model already downloaded: $(Split-Path $Dest -Leaf)" -ForegroundColor Green
        return
    }
    Write-Host "  ↓  Downloading $(Split-Path $Dest -Leaf) ..." -ForegroundColor Yellow
    Write-Host "     from: $Url"
    $tmpDest = "$Dest.part"
    try {
        Invoke-WebRequest -Uri $Url -OutFile $tmpDest -UseBasicParsing
        Move-Item -Path $tmpDest -Destination $Dest
        $size = (Get-Item $Dest).Length / 1MB
        Write-Host "  ✓  Download complete: $([Math]::Round($size, 0)) MB" -ForegroundColor Green
    }
    catch {
        if (Test-Path $tmpDest) { Remove-Item $tmpDest -Force }
        throw "Download failed: $_"
    }
}

function Test-ServerHealth([string]$BaseUrl) {
    try {
        $resp = Invoke-RestMethod -Uri "$BaseUrl/health" -TimeoutSec 5 -ErrorAction Stop
        return $true
    }
    catch {
        return $false
    }
}

# ---------------------------------------------------------------------------
# Step 1: Check llama-server
# ---------------------------------------------------------------------------
Write-Header "Step 1 — Check llama-server availability"

if (Test-LlamaServer) {
    Write-Host "  ✓  llama-server found on PATH" -ForegroundColor Green
} else {
    Write-Host "  ✗  llama-server NOT found on PATH" -ForegroundColor Red
    Write-Host ""
    Write-Host "  Download a pre-built Windows binary from:" -ForegroundColor Yellow
    Write-Host "  https://github.com/ggml-org/llama.cpp/releases" -ForegroundColor Yellow
    Write-Host ""
    Write-Host "  Look for: llama-<version>-bin-win-cpu-x64.zip (CPU-only, no GPU required)"
    Write-Host "  Extract llama-server.exe and add its directory to your PATH, or set"
    Write-Host "  the -LlamaServer parameter of this script to its full path."
    Write-Host ""
    Write-Host "  Continuing to download model file regardless..." -ForegroundColor Yellow
}

# ---------------------------------------------------------------------------
# Step 2: Download model
# ---------------------------------------------------------------------------
Write-Header "Step 2 — Download GGUF model"

$ModelDirFull = [System.IO.Path]::GetFullPath($ModelDir)
if (-not (Test-Path $ModelDirFull)) {
    New-Item -ItemType Directory -Path $ModelDirFull | Out-Null
    Write-Host "  Created model directory: $ModelDirFull"
}

$PrimaryDest  = Join-Path $ModelDirFull $PRIMARY_MODEL
$FallbackDest = Join-Path $ModelDirFull $FALLBACK_MODEL

Write-Host "  Primary model  : $PRIMARY_MODEL (~2.0 GB)"
Write-Host "  Fallback model : $FALLBACK_MODEL (~1.3 GB)"
Write-Host ""
Write-Host "  Downloading primary model (Qwen2.5-VL-3B) ..." -ForegroundColor Cyan
Download-Model -Url $PRIMARY_URL -Dest $PrimaryDest

# ---------------------------------------------------------------------------
# Step 3: Print launch command
# ---------------------------------------------------------------------------
Write-Header "Step 3 — Launch llama-server"

Write-Host "  Run this command in a separate terminal before starting the pipeline:" -ForegroundColor Yellow
Write-Host ""
Write-Host "  $LlamaServer ``" -ForegroundColor White
Write-Host "    --model `"$PrimaryDest`" ``" -ForegroundColor White
Write-Host "    --host 127.0.0.1 --port 8080 ``" -ForegroundColor White
Write-Host "    --ctx-size 8192 ``" -ForegroundColor White
Write-Host "    --no-gpu -ngl 0 ``" -ForegroundColor White
Write-Host "    --threads $(([System.Environment]::ProcessorCount / 2))" -ForegroundColor White
Write-Host ""
Write-Host "  Fallback (SmolVLM2, faster but less accurate):"
Write-Host "  $LlamaServer --model `"$FallbackDest`" --host 127.0.0.1 --port 8080 --ctx-size 4096 --no-gpu -ngl 0"
Write-Host ""

# ---------------------------------------------------------------------------
# Step 4: Enable in .env
# ---------------------------------------------------------------------------
Write-Header "Step 4 — Configure .env"

$EnvFile = Join-Path $PSScriptRoot "..\.env"
if (Test-Path $EnvFile) {
    $content = Get-Content $EnvFile -Raw
    if ($content -match "DWG_VLM_ENABLED=false") {
        Write-Host "  → To enable VLM, edit .env and change:"
        Write-Host "        DWG_VLM_ENABLED=false  →  DWG_VLM_ENABLED=true" -ForegroundColor Yellow
    } elseif ($content -match "DWG_VLM_ENABLED=true") {
        Write-Host "  ✓  DWG_VLM_ENABLED=true already set in .env" -ForegroundColor Green
    } else {
        Write-Host "  → DWG_VLM_ENABLED not found in .env — add it:"
        Write-Host "        DWG_VLM_ENABLED=true" -ForegroundColor Yellow
    }
} else {
    Write-Host "  .env not found at $EnvFile — copy .env.example to .env first."
}

# ---------------------------------------------------------------------------
# Step 5: Health check (if server is already running)
# ---------------------------------------------------------------------------
Write-Header "Step 5 — Server health check"

$BaseUrl = "http://127.0.0.1:8080"
if (Test-ServerHealth $BaseUrl) {
    Write-Host "  ✓  llama-server is already running at $BaseUrl — PASS" -ForegroundColor Green
} else {
    Write-Host "  ·  Server not yet running (start it with the command above, then the pipeline will use it)" -ForegroundColor Gray
}

Write-Host ""
Write-Host "Setup complete." -ForegroundColor Green
Write-Host ""
