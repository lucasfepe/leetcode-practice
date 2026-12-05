#!/usr/bin/env bash
# One-command start for macOS/Linux:  ./start.sh
# git pull -> install what changed -> build the UI if needed -> start the app -> open the browser.
set -euo pipefail
cd "$(dirname "$0")"
ROOT="$(pwd)"
PORT="${PORT:-8765}"
URL="http://127.0.0.1:${PORT}"

step() { printf '\033[36m== %s\033[0m\n' "$1"; }
sha() { if command -v sha256sum >/dev/null; then sha256sum | cut -d' ' -f1; else shasum -a 256 | cut -d' ' -f1; fi; }
open_url() {
  if command -v open >/dev/null; then open "$1"
  elif command -v xdg-open >/dev/null; then xdg-open "$1" >/dev/null 2>&1
  else echo "Open $1 in your browser."; fi
}
files_hash() {
  for p in "$@"; do
    if [ -d "$p" ]; then find "$p" -type f | LC_ALL=C sort | while read -r f; do printf '%s:' "$f"; sha < "$f"; done
    elif [ -f "$p" ]; then printf '%s:' "$p"; sha < "$p"; fi
  done | sha
}

if curl -fsS -m 2 "$URL/api/health" >/dev/null 2>&1; then
  echo "The app is already running at $URL"; open_url "$URL"; exit 0
fi

step "git pull"
git pull --ff-only || echo "WARNING: git pull did not complete (offline, no remote yet, or local changes). Starting with the files on this computer."

step "Python environment"
PY="$ROOT/.venv/bin/python"
if [ ! -x "$PY" ]; then
  PYTHON="$(command -v python3 || command -v python || true)"
  [ -n "$PYTHON" ] || { echo "Python 3.10+ is needed. Install it, then run this again."; exit 1; }
  "$PYTHON" -m venv .venv
fi
REQ_HASH="$(sha < requirements.txt)"
if [ ! -f .venv/.requirements.sha256 ] || [ "$(cat .venv/.requirements.sha256)" != "$REQ_HASH" ]; then
  echo "Installing Python packages..."
  "$PY" -m pip install --disable-pip-version-check -q -r requirements.txt
  echo "$REQ_HASH" > .venv/.requirements.sha256
else
  echo "Python packages are up to date."
fi

step "Frontend"
SRC_HASH="$(files_hash frontend/src frontend/index.html frontend/vite.config.ts frontend/package-lock.json frontend/tsconfig.json frontend/scripts)"
if [ ! -f frontend/dist/index.html ] || [ ! -f frontend/dist/.build.sha256 ] || [ "$(cat frontend/dist/.build.sha256)" != "$SRC_HASH" ]; then
  command -v npm >/dev/null || { echo "Node.js 16+ is needed to build the UI. Install it, then run this again."; exit 1; }
  NPM_CACHE=()
  [ -n "${NPM_CONFIG_CACHE:-}" ] || NPM_CACHE=(--cache "$ROOT/.cache/npm")
  (
    cd frontend
    LOCK_HASH="$(sha < package-lock.json)"
    if [ ! -f node_modules/.package-lock.sha256 ] || [ "$(cat node_modules/.package-lock.sha256)" != "$LOCK_HASH" ]; then
      echo "Installing frontend packages..."
      npm ci --no-audit --no-fund "${NPM_CACHE[@]}"
      echo "$LOCK_HASH" > node_modules/.package-lock.sha256
    fi
    echo "Building the UI..."
    npm run build --silent
  )
  echo "$SRC_HASH" > frontend/dist/.build.sha256
else
  echo "UI is up to date."
fi

if [ ! -f .env ]; then
  cp .env.example .env
  echo "WARNING: Created .env from .env.example. Put your ANTHROPIC_API_KEY in it to turn the coach on."
fi

step "Starting on $URL"
echo "Keep this terminal open while you practise. Closing it stops the app (Ctrl+C also stops it)."
(
  for _ in $(seq 1 60); do
    if curl -fsS -m 1 "$URL/api/health" >/dev/null 2>&1; then open_url "$URL"; exit 0; fi
    sleep 0.5
  done
) &
exec "$PY" -m uvicorn app.main:app --host 127.0.0.1 --port "$PORT"
