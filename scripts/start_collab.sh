#!/usr/bin/env bash
set -euo pipefail

WORKSPACE="${1:-.}"
PORT="${2:-8765}"
CONFIG="${3:-}"
BACKENDS="${4:-}"

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
PYTHON_EXE="python3"
if [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
  PYTHON_EXE="$REPO_ROOT/.venv/bin/python"
fi

export PYTHONPATH="$REPO_ROOT/src${PYTHONPATH:+:$PYTHONPATH}"

ARGS=(-m collab_mcp.server --workspace "$WORKSPACE" --transport streamable-http --host 127.0.0.1 --port "$PORT")
if [[ -n "$CONFIG" ]]; then
  ARGS+=(--config "$CONFIG")
else
  ARGS+=(--allow-unauthenticated)
fi
if [[ -n "$BACKENDS" ]]; then
  ARGS+=(--backends "$BACKENDS")
fi

echo "Starting collab-mcp on http://127.0.0.1:${PORT}/mcp"
exec "$PYTHON_EXE" "${ARGS[@]}"
