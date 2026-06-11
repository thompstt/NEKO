#!/usr/bin/env bash
## NEKO Server - macOS install script
## Requires: Python 3.10+, Node.js 18+
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"

# --- Python venv ---
VENV="$ROOT/venv"
if [ ! -d "$VENV" ]; then
    echo "Creating venv..."
    python3 -m venv "$VENV"
fi

echo "Installing PyTorch..."
"$VENV/bin/pip" install torch

echo "Installing neko-server..."
"$VENV/bin/pip" install -e "$ROOT/neko-server[dev]"

# --- Web UI ---
if [ -f "$ROOT/neko-web/package.json" ]; then
    echo "Installing web UI dependencies..."
    (cd "$ROOT/neko-web" && npm install)
fi

echo ""
echo "Done. Start with:"
echo "  ./venv/bin/neko serve"
echo "  cd neko-web && npm run dev"
