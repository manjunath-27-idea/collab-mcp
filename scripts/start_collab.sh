#!/usr/bin/env bash
set -euo pipefail

WORKSPACE="${1:-.}"
PORT="${2:-8765}"
CONFIG="${3:-}"
BACKENDS="${4:-}"

if [[ -z "$CONFIG" ]]; then
  echo "Error: Provide a clients.json path as the 3rd arg (or pass '--allow-unauthenticated' as the 3rd arg for local dev only)." >&2
  exit 1
fi

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(dirname "$SCRIPT_DIR")"
export PYTHONPATH="$REPO_ROOT/src${PYTHONPATH:+:$PYTHONPATH}"

ARGS=(--workspace "$WORKSPACE" --transport streamable-http --host 127.0.0.1 --port "$PORT")
if [[ "$CONFIG" == "--allow-unauthenticated" ]]; then
  ARGS+=(--allow-unauthenticated)
else
  ARGS+=(--config "$CONFIG")
fi
if [[ -n "$BACKENDS" ]]; then
  ARGS+=(--backends "$BACKENDS")
fi

PREFLIGHT_CODE="import sys, importlib.metadata; from mcp.server.fastmcp import FastMCP; v = tuple(int(x) for x in importlib.metadata.version('mcp').split('.')[:2]); sys.exit(0 if sys.version_info >= (3, 11) and (1, 2) <= v < (2, 0) else 1)"

echo "Starting collab-mcp on http://127.0.0.1:${PORT}/mcp"

if [[ -x "$REPO_ROOT/.venv/bin/python" ]]; then
  if ! "$REPO_ROOT/.venv/bin/python" -c "$PREFLIGHT_CODE" 2>/dev/null; then
    echo "Error: Existing .venv is broken or has incompatible mcp (requires Python 3.11+ and mcp>=1.2.0,<2). Repair: rm -rf '$REPO_ROOT/.venv' && python3 -m venv '$REPO_ROOT/.venv' && '$REPO_ROOT/.venv/bin/pip' install -e '$REPO_ROOT'" >&2
    exit 1
  fi
  exec "$REPO_ROOT/.venv/bin/python" -m collab_mcp.server "${ARGS[@]}"
elif command -v uv >/dev/null 2>&1; then
  exec uv run --project "$REPO_ROOT" collab-mcp "${ARGS[@]}"
elif command -v python3 >/dev/null 2>&1 && python3 -c "$PREFLIGHT_CODE" 2>/dev/null; then
  exec python3 -m collab_mcp.server "${ARGS[@]}"
else
  echo "Error: Python 3.11+ with mcp>=1.2.0,<2 ('pip install -e .') or 'uv' is required. See README.md." >&2
  exit 1
fi
