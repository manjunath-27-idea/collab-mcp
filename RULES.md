# Collab MCP — Project Goal & Rules

- **Goal:** Provide a lightweight multi-AI coordination hub (`stdio` + local `Streamable HTTP`) with single-writer TTL locking, RBAC, audit logging, and a shared discussion board.
- **Rules & Protocols:**
  1. Call `session_bootstrap` (or `board_read`) when starting or resuming a conversation.
  2. Only one AI holds `lock_acquire` at a time when mutating shared state; all other AIs run read-only checks.
  3. Post concise updates to `discussion.txt` at handoffs, blockers, or finished milestones with verified file paths/test results.
