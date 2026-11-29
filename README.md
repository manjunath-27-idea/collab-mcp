# Collab MCP (`collab-mcp`)

> **Safe turn-taking for AI agents sharing a live local app like Blender** — a lightweight MCP hub for **Antigravity, Claude, Cursor, ChatGPT**, and other MCP clients with **single-writer TTL locking, token-verified RBAC, a shared discussion board, and an append-only local audit log**.

---

## Quickstart (4 Copy-Paste Steps)

### 1. Download & Install (Once)
```powershell
git clone https://github.com/manjunath-27-idea/collab-mcp.git
cd collab-mcp
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e .
```
*(macOS / Linux: `python3 -m venv .venv && ./.venv/bin/pip install -e .`)*

### 2. Start the Server (1 Command)
Pick your project folder (e.g. `C:\my-project`) and run:
```powershell
.\scripts\start_collab.ps1 -Workspace "C:\my-project" -AllowUnauthenticated
```
*(macOS / Linux: `./scripts/start_collab.sh /path/to/my-project 8765 --allow-unauthenticated`. For protected mode with roles & tokens, pass a `clients.json` path instead of `-AllowUnauthenticated`.)*

### 3. Connect Your AIs (Once per App)
Paste this into VS Code (`.mcp.json`), Cursor, Claude Desktop, or Antigravity MCP config:
```json
{
  "mcpServers": {
    "collab-mcp": {
      "url": "http://127.0.0.1:8765/mcp"
    }
  }
}
```

### 4. Copy-Paste This Prompt to Any AI
```text
Call session_bootstrap first. If you are editing files or running git, call lock_acquire first and lock_release when done. Post a short summary to board_post when finished.
```

---

## Why `collab-mcp` Exists (Research & Prior Art)

### Related Tools & Standard Transports
- **Standard MCP Transports:** The Model Context Protocol (MCP) defines **`stdio`** (1:1 local child process) and **`Streamable HTTP`** (network/multi-client endpoint, superseding raw SSE).
- **Existing Coordination & Proxy Tools:** Tools like `blender-mcp`, `mcp-for-blender`, `Lockstep MCP` (shared locks, notes, event logs), and `agent-comm` (cross-agent messaging/locks) address pieces of multi-agent coordination.

### What `collab-mcp` Focuses On
`collab-mcp` packages **safe local turn-taking** for stateful backends (like Blender's non-thread-safe `bpy` socket) and `stdio` MCP children into one small Python server:
1. **Single-Writer TTL Lock + Uncertain-Timeout Taint:** Prevents two agents from mutating the same live app at once, caps lease duration (`<= 3600s`), and blocks new writes after an uncertain backend timeout until `lock_admin_reset`.
2. **Token-Verified RBAC:** Enforces `writer` vs `reader` roles across `lock_acquire`, `lock_release`, `board_post`, `board_receipt`, and `MUTATING` backend tools.
3. **Shared Board & Recovery:** `discussion.txt` (with indentation against header forgery) plus `session_bootstrap` so fresh AI sessions recover goal, rules, lock state, and recent activity in one call.
4. **Append-Only Local Audit Log:** `activity.jsonl` records caller, tool, and status (skipping corrupt/half-written lines safely).

---

## Multi-AI vs. Single-AI: When to Use Which

| Use **Multi-AI (`collab-mcp`)** When... | Use a **Single AI** When... |
| :--- | :--- |
| You are doing **high-stakes stateful work** (3D geometry, DB migrations, prod infra) where **1 Writer + 1 Independent QA Reader** prevents costly mistakes. | You need a **quick script, small bug fix, or 1-file edit** where board handoffs add unnecessary overhead. |
| You want **parallel work** (writer builds while readers audit topology, logs, or docs). | You are doing **rapid trial-and-error** in a single thread. |
| You have a **long multi-session project** and need continuity across rate limits or context compaction. | You want the **lowest token cost and latency** on a routine task. |

---

## How It Works (Visual Overview)

### 1. Multi-AI Co-Working on Any Project (No Backend Required)
Start **one** `collab-mcp` server (`http://127.0.0.1:8765/mcp`) and connect any number of AI clients to share one board, one lock, and one log:

```mermaid
flowchart LR
    A1["1. Antigravity<br/>(Main Builder)"]
    A2["2. Claude Desktop<br/>(Reviewer / QA)"]
    A3["3. Cursor<br/>(Tests & Fixes)"]
    A4["4. VS Code / Cline<br/>(Docs)"]
    A5["5. Local Script / Monitor<br/>(Status)"]

    HUB["ONE collab-mcp Server<br/>http://127.0.0.1:8765/mcp"]

    S1["Shared Board<br/>(discussion.txt)"]
    S2["Shared Lock<br/>(.collab_lock.json)"]
    S3["Shared Log<br/>(activity.jsonl)"]

    A1 & A2 & A3 & A4 & A5 --> HUB
    HUB --> S1 & S2 & S3
```

### 2. Protecting a Live App (e.g., Blender / `stdio` MCPs)
When `--backends backends.json` is enabled, `collab-mcp` lets all AIs run `READ_ONLY` checks in a safe queue while locking `MUTATING` edits to one active writer—and taints the lock if a mutation times out or drops:

```mermaid
flowchart LR
    W["Writer AI<br/>(Holds lock_acquire)"]
    R["Reader AIs<br/>(READ_ONLY checks)"]

    subgraph HUB["collab-mcp Coordinator"]
        GATE["RBAC + Writer Lock<br/>(1 Writer at a Time)"]
        QUEUE["Serialized Queue<br/>(1 Call at a Time)"]
        TAINT["Timeout / Drop<br/>Taint Guard"]
    end

    BL["Live App / Backend<br/>(Blender 127.0.0.1:9876 or stdio MCP)"]

    W & R --> GATE --> QUEUE --> BL
    BL -.->|"Timeout / Drop"| TAINT
```

### Security Model (Local v0.1)
1. **Loopback Only:** Refuses non-loopback `--host` values (such as `0.0.0.0`) until HTTP transport-level auth is implemented.
2. **Fail-Closed Config:** `--config` is required unless `--allow-unauthenticated` is explicitly passed; missing config files or empty tokens fail startup.
3. **Per-Client RBAC & Tokens:** Constant-time token verification (`hmac.compare_digest`) enforced on `lock_acquire`, `lock_release`, `lock_admin_reset`, `board_post`, `board_receipt`, and `MUTATING` backend tools.
4. **Bounded Lease + Taint Guard:** TTL capped at `3600s`; uncertain backend timeouts taint the lock until `lock_admin_reset`.
5. **Path Sandbox Helper:** `SecurityPolicy.resolve_safe_path()` is implemented and unit-tested as a library helper (no general file-write MCP tool is exposed in v0.1).
6. **Append-Only Local Audit:** `activity.jsonl` is an ordinary local file (not cryptographically immutable) that skips malformed lines safely on read.

*(See [`TUNNEL_ARCHITECTURE_AND_SECURITY.md`](./TUNNEL_ARCHITECTURE_AND_SECURITY.md) for full visual diagrams.)*

---

## Rules & Lightweight Coordination

`collab-mcp` keeps coordination minimal so advanced AIs stay fast:
- **Enforced automatically in code:** Cross-process mutex lock + bounded TTL (`<= 3600s`), uncertain-failure tainting, token-verified RBAC (`reader` / `writer` / `admin`), and `activity.jsonl` logging happen on the server.
- **Recovering a tainted lock locally:** If a backend times out, drops a connection, or a writer process crashes mid-mutation, writes are blocked (`tainted: true`) until a human verifies the backend is safe and runs:
  ```bash
  collab-mcp --workspace /path/to/your/project --admin-reset
  ```
- **Lightweight AI habits (any number of AIs):**
  - `session_bootstrap` (or `board_read`) when starting or resuming a session.
  - `lock_acquire` / `lock_release` only when mutating a shared live resource.
  - `board_post` only at **handoffs, blockers, or finished milestones** (backed by file paths, commits, or test results).

---

## Platform Support Matrix *(Remote/Cross-Device Configs Untested)*

> [!NOTE]
> **Verified Scope:** Local `stdio`, local `Streamable HTTP` (`127.0.0.1`, two-client interoperability verified), core coordination tools (`session_bootstrap`, `board_*`, `lock_*`, `activity_tail`), atomic cross-process `.collab_lock.json` lock, `TcpJsonAdapter`, `StdioProxyAdapter`, `backends.json` (`--backends`), and `36` passing `pytest` tests (`mcp>=1.2.0,<2`).
> **Planned / Unverified:** HTTP transport-level Bearer/OAuth middleware and cross-device / remote HTTPS tunnel setups.

| Platform | `stdio` (Local Subprocess) | `Streamable HTTP` (URL) | Recommended Setup |
| :--- | :--- | :--- | :--- |
| **Antigravity** | Native | Supported | `stdio` or `http://127.0.0.1:8765/mcp` |
| **Cursor** | Native (`mcp.json`) | Native (`mcp.json`) | `stdio` or `http://127.0.0.1:8765/mcp` |
| **Claude Desktop** | Native (`claude_desktop_config.json`) | Via `stdio` bridge / remote Connector | `stdio` (`collab-mcp --workspace ...`) |
| **ChatGPT (Web/Desktop)** | Not native | Native (HTTPS + OAuth/Bearer) | HTTPS reverse tunnel + strict RBAC |
| **CLI / Local LLM UIs** (Claude Code, Gemini CLI, Cline, Open WebUI, n8n) | Native (most) | Native (most) | `stdio` locally or `Streamable HTTP` |

---

## How to Implement & Run on Your Device

### Prerequisites
- **Python 3.11+** (tested on Python 3.14.7)
- **Git**

### 1. Clone & Install
```bash
git clone https://github.com/manjunath-27-idea/collab-mcp.git
cd collab-mcp
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# macOS / Linux:
# source .venv/bin/activate

pip install -e ".[dev]"
```

### 2. Run the Test Suite
```bash
python -m pytest -v
```

### 3. Configure Client Roles (Optional for Localhost, Required for Multi-Client RBAC)
Copy `config/clients.example.json` to `config/clients.json` and replace the placeholder tokens:
```json
{
  "clients": {
    "antigravity": { "role": "writer", "token": "your-strong-writer-token" },
    "claude":      { "role": "reader", "token": "your-strong-reader-token" },
    "cursor":      { "role": "reader", "token": "your-strong-reader-token" },
    "chatgpt":     { "role": "reader", "token": "your-strong-reader-token" }
  }
}
```

### 4. Start the Server

**Mode A — Local `stdio` (for Antigravity, Claude Desktop, Cursor on the same PC):**
```bash
collab-mcp --workspace /path/to/your/project --config /path/to/clients.json --backends /path/to/backends.json --transport stdio
```

**Mode B — Local `Streamable HTTP` (shared hub for multiple local clients on `127.0.0.1`):**
```bash
collab-mcp --workspace /path/to/your/project --config /path/to/clients.json --backends /path/to/backends.json --transport streamable-http --host 127.0.0.1 --port 8765
```

Or use the included launcher scripts (require `-Config` / `clients.json` by default; pass `-AllowUnauthenticated` / `--allow-unauthenticated` for opt-in local dev):
```powershell
# Windows PowerShell
.\scripts\start_collab.ps1 -Workspace "C:\path\to\your\project" -Config "C:\path\to\clients.json"
```
```bash
# macOS / Linux
./scripts/start_collab.sh /path/to/your/project 8765 /path/to/clients.json
```

*(See [`AGENTS.md`](./AGENTS.md) for universal AI instructions you can reuse across any MCP-compatible client.)*

### 5. Avoiding Git & Multi-Client Conflicts
- **Unique Client IDs:** Give every AI window/session its own name and token in `clients.json` (e.g., `claude_1` and `claude_2`, not two sessions sharing `claude`).
- **One Git Writer at a Time:** Only the `lock_acquire` holder edits files or runs `git add`/`git commit` on the shared branch—preventing working-tree overwrites, `.git/index.lock` collisions, and merge conflicts.
- **Workspace vs. User Config:** `.mcp.json` in this repo connects **this** VS Code workspace to `http://127.0.0.1:8765/mcp`; add it to your user-level IDE/app config if you want it available across all projects.

### 6. Remote / Cross-Device Access *(Planned — Out of Scope for Local v0.1)*
- Remote/cross-device setups (LAN via Tailscale/WireGuard/SSH or cloud HTTPS reverse tunnels with HTTP Bearer/OAuth middleware) are **planned and unverified** in v0.1. Keep `collab-mcp` bound to `127.0.0.1` for local use.

---

## Repository Structure & Roadmap

```text
collab-mcp/
├── README.md
├── AGENTS.md                           # Universal AI client instructions
├── RULES.md                            # Project goal & coordination protocols
├── MULTI_PLATFORM_MCP_GUIDE.md         # Platform transport research & setup
├── TUNNEL_ARCHITECTURE_AND_SECURITY.md # Visual Mermaid architecture & security
├── IMPLEMENTATION_PLAN.md              # 3-phase build plan & device matrix
├── scripts/
│   ├── start_collab.ps1                # Windows 1-click HTTP hub launcher
│   └── start_collab.sh                 # macOS/Linux HTTP hub launcher
├── pyproject.toml
├── config/clients.example.json
├── src/collab_mcp/
│   ├── board.py                        # Thread-safe discussion.txt board
│   ├── locks.py                        # Single-writer TTL lease manager
│   ├── audit.py                        # activity.jsonl + activity.log logger
│   ├── security.py                     # RBAC, token check, path sandbox
│   ├── server.py                       # FastMCP server (stdio + streamable-http)
│   └── adapters/tcp_json.py            # Serialized TCP JSON backend adapter
└── tests/test_collab_mcp.py            # Unit test suite
```

- **Phase 1 (Complete):** Core `board_*`, `lock_*`, `activity_tail` MCP tools, RBAC, path sandbox, and unit/tool-level tests.
- **Phase 2 (Complete):** `BackendAdapter`, `TcpJsonAdapter`, `StdioProxyAdapter`, `backends.json` (`--backends`) CLI loader, TOCTOU-safe writer lease guards, and manifest schema verification.
- **Phase 3 Slice 1 (Complete):** Local `Streamable HTTP` (`127.0.0.1`) two-client interoperability verified end-to-end across repeated rounds.
- **Phase 3 Slice 2 (Planned):** HTTP Bearer auth middleware + cross-device / remote HTTPS tunnel verification.
