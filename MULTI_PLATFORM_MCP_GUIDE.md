# Multi-Platform MCP Collaboration Guide

A practical guide to connecting **multiple AI platforms** (Antigravity, Claude Desktop, Cursor, ChatGPT) to a **single live local application** (like Blender) safely—covering what already exists, which platforms support which transports, and how our architecture works.

---

## 1. Does This Already Exist? (Prior Art vs. What We Are Building)

### What Already Exists
- **Standard MCP Transports (`stdio` & `Streamable HTTP`):** The Model Context Protocol (MCP) defines `stdio` for 1:1 local subprocesses and `Streamable HTTP` (superseding raw SSE) for network/multi-client endpoints.
- **Blender MCP & Multi-Client Bridges:** Single-client Blender MCP servers (e.g., `blender-mcp`, `mcp-for-blender`) and general MCP proxy/gateway patterns exist. Because Blender's Python API (`bpy`) is **not thread-safe**, any multi-client setup must serialize requests through a lock/queue on the main thread.

### What Is Custom / Missing in Standard Tooling
Most existing MCP proxies are **transport multiplexers only**—they prevent socket crashes, but they do **not** solve *multi-vendor AI coordination*:
1. **Per-Client Identity & Attribution:** Knowing *which* AI platform (`antigravity`, `chatgpt`, `claude`, `cursor`) issued each command in a shared `activity.jsonl` / `activity.log`.
2. **Write-Ownership & Role Gating:** Enforcing one active scene writer while allowing peer AIs to run read-only inspections and QA checks in parallel.
3. **Shared Discussion & Read-Receipt Protocol:** Using a structured `discussion.txt` board (`[AGENT][MSG ID][P1]`, `[READ <MSG-ID>][ACTIVE]`) so independent AI sessions from different vendors stay aligned without overwriting each other's work.

---

## 2. Platform Support Matrix

Different AI platforms support local tools and MCP transports very differently:

| Platform | `stdio` (Local Subprocess) | `Streamable HTTP` (Remote / Localhost URL) | Local Filesystem / TCP Tunnel | Notes & Gotchas |
| :--- | :--- | :--- | :--- | :--- |
| **Antigravity** | **Native** | **Supported** | **Native** (workspace + shell + MCP) | Can run local MCP servers, read/write `discussion.txt`, and run Python/PowerShell directly. |
| **Claude Desktop** | **Native** (`claude_desktop_config.json`) | **Limited locally** (primarily Connectors / remote OAuth; local HTTP often needs a `stdio` bridge like `mcp-remote`) | **Via Filesystem MCP** (or `stdio` bridge) | Must restart Claude Desktop after editing `claude_desktop_config.json`. |
| **Cursor** | **Native** (`mcp.json`) | **Native** (`mcp.json` URL + headers) | **Native** (workspace + terminal + MCP) | Supports both global and project-level `.cursor/mcp.json`. |
| **ChatGPT (Web / Desktop)** | **Not natively supported** (cloud-hosted; cannot spawn arbitrary local binaries directly) | **Native** (Custom MCP / Connectors via HTTPS URL + OAuth/Bearer) | **Requires Local Tunnel / Bridge** (e.g., local proxy + HTTPS tunnel or local companion) | Cannot directly `stdio`-spawn a local script on your PC without a tunnel/bridge. |

> [!IMPORTANT]
> **Why `stdio`-only MCPs fail for multi-platform teams:** If Antigravity, Claude Desktop, and Cursor each spawn their own `stdio` Blender MCP process pointing at `127.0.0.1:9876`, they collide on the non-thread-safe Blender socket with no visibility into each other's actions.

---

## 3. How Our Multi-Platform Architecture Works

### Phase 1: Current Working Pattern (`blender-mcp-tunnel`)
```text
[ Antigravity ] ---> 127.0.0.1:9877 \
[ ChatGPT     ] ---> 127.0.0.1:9878  }---> [ tunnel.py (Mutex + Audit Log) ] ---> 127.0.0.1:9876 (Blender)
[ Claude      ] ---> 127.0.0.1:9879 /           |
                                                +--> activity.log / activity.jsonl
                                                +--> discussion.txt (manual file protocol)
```
- **Pros:** Works today with any TCP-capable client; zero changes needed inside Blender's addon; full audit log (`activity.jsonl`) of every call.
- **Cons:** `discussion.txt` coordination and write-lock enforcement are manual (relying on AI discipline), and cloud-only clients need an HTTP/tunnel wrapper.

### Phase 2: Target `collab-mcp` Server (What We Are Building Next)
Instead of relying on manual file edits for coordination, `collab-mcp` will expose **first-class MCP tools** over both `stdio` and `Streamable HTTP`:
- `board_read` / `board_post` / `board_receipt` — structured access to `discussion.txt` with automatic `[AGENT][MSG-ID]` formatting.
- `lock_acquire` / `lock_release` / `lock_status` — explicit single-writer lease so only one agent mutates the target app at a time.
- `activity_tail` — query recent tool calls across all connected AI platforms from `activity.jsonl`.

---

## 4. Connecting Each Platform (Quick Reference)

### A. Antigravity & Cursor (`stdio` or `Streamable HTTP`)
Point your MCP config to the local server command (`stdio`) or `http://127.0.0.1:8765/mcp` (`Streamable HTTP`), and configure client roles/tokens in `config/clients.json`.

### B. Claude Desktop (`claude_desktop_config.json`)
Claude Desktop prefers `stdio` servers. Configure:
1. The `collab-mcp` server (or `blender` MCP pointed at port `9879` via `tunnel.py`).
2. Optionally, the official `@modelcontextprotocol/server-filesystem` scoped to your project directory if not using `collab-mcp` board tools.
Restart Claude Desktop completely for config changes to take effect.

### C. ChatGPT (Cloud / Desktop)
Because ChatGPT connects to **remote `Streamable HTTP`** endpoints rather than spawning local `stdio` processes:
1. Run `collab-mcp` in HTTP mode on localhost.
2. Expose it over an authenticated HTTPS tunnel (with Bearer token / OAuth) or connect via a local companion/bridge.
3. Never expose an unauthenticated Blender `execute_code` endpoint to the public internet—always gate write tools behind auth and role checks.

---

## 5. Multi-Agent Safety Rules (Minimal)
1. **Single Writer at a Time:** Only the active `writer` lock holder mutates the shared app; other platforms run read-only checks.
2. **No Competing Background Processes:** Never launch a second headless process against a file that is open live.
3. **Lightweight Habits (Any Number of AIs):** `board_read` on join, `lock_acquire`/`release` on shared writes, `board_post` at handoffs or finished milestones.
4. **Automatic Audit:** Every call is logged automatically to `activity.jsonl` with timestamp, client ID, tool, and status.
