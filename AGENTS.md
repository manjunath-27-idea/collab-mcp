# Collab MCP — Universal Agent Instructions (`AGENTS.md`)

This repository is **`collab-mcp`**, a lightweight local MCP hub for safe multi-AI turn-taking on shared workspaces and stateful apps (such as Blender or `stdio` MCP servers).

## Project Structure & Verification
- **Source:** `src/collab_mcp/` (`board.py`, `locks.py`, `audit.py`, `security.py`, `server.py`, `config_loader.py`, `adapters/`)
- **Tests:** `tests/test_collab_mcp.py` — run with:
  ```bash
  python -m pytest -v
  ```

## Collaboration Workflow (Any AI Client)
1. **Use a unique client ID:** Each AI window/session must use its own `agent` name and token (e.g., `claude_desktop`, `claude_code`, `vscode`, `chatgpt`) so two sessions never share one lock identity.
2. **On session start / resume:** Call `session_bootstrap` (or `board_read`) to read `RULES.md`, `lock_status`, `board_tail`, and `recent_activity`.
3. **If `goal_defined` is `false`:** Do not invent a goal or mutate files; ask the user for the goal/plan first.
4. **Before mutating shared files or running Git writes:** Call `lock_acquire` and wait until granted; release with `lock_release` when done. This prevents working-tree overwrites, `.git/index.lock` races, and branch merge conflicts. Peer AIs run `READ_ONLY` checks without taking the lock.
5. **Keep the board concise:** Call `board_post` only at handoffs, blockers, or finished milestones (with verified file paths, commits, or test results).
6. **Tainted lock recovery:** If a lock becomes `tainted: true` after a backend timeout or crash, do not bypass it—ask the user to verify the backend and run `collab-mcp --workspace <path> --admin-reset`.
