## NEKO Server - Windows install script
## Requires: Python 3.10+, CUDA toolkit 12.1, Node.js 18+

$ErrorActionPreference = "Stop"
$root = $PSScriptRoot

# --- Python venv ---
$venv = Join-Path $root "venv"
if (-not (Test-Path $venv)) {
    Write-Host "Creating venv..."
    python -m venv $venv
}
$pip = Join-Path $venv "Scripts\pip.exe"

Write-Host "Installing PyTorch (CUDA 12.1)..."
& $pip install torch --index-url https://download.pytorch.org/whl/cu121

Write-Host "Installing ONNX Runtime GPU (CUDA 12)..."
& $pip install onnxruntime-gpu==1.20.1

Write-Host "Installing neko-server..."
& $pip install -e (Join-Path $root "neko-server[dev]")

# --- Web UI ---
$web = Join-Path $root "neko-web"
if (Test-Path (Join-Path $web "package.json")) {
    Write-Host "Installing web UI dependencies..."
    Push-Location $web
    npm install
    Pop-Location
}

Write-Host ""
Write-Host "Done. Start with:"
Write-Host "  .\venv\Scripts\neko.exe serve"
Write-Host "  cd neko-web && npm run dev"
