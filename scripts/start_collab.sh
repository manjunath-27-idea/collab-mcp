#!/usr/bin/env bash
set -euo pipefail

WORKSPACE="${1:-.}"
PORT="${2:-8765}"
CONFIG="${3:-}"
BACKENDS="${4:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
export PYTHONPATH="$REPO_ROOT/src${PYTHONPATH:+:$PYTHONPATH}"

ARGS=(--workspace "$WORKSPACE" --transport streamable-http --host 127.0.0.1 --port "$PORT")
if [[ -n "$CONFIG" ]]; then
  ARGS+=(--config "$CONFIG")
else
  ARGS+=(--allow-unauthenticated)
fi
if [[ -n "$BACKENDS" ]]; then
  ARGS+=(--backends "$BACKENDS")
fi

echo "Starting collab-mcp on http://127.0.0.1:${PORT}/mcp"

if [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
  exec "$REPO_ROOT/.venv/bin/python" -m collab_mcp.server "${ARGS[@]}"
elif command -v uv >/dev/null 2>&1; then
  exec uv run --project "$REPO_ROOT" collab-mcp "${ARGS[@]}"
elif command -v python3 >/dev/null 2>&1 && python3 -c "import sys, mcp; sys.exit(0 if sys.version_info >= (3, 11) else 1)" 2>/dev/null; then
  exec python3 -m collab_mcp.server "${ARGS[@]}"
else
  echo "Error: Python 3.11+ with 'pip install -e .' (or 'uv') is required. See README.md." >&2
  exit 1
fi
