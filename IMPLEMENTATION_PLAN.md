# `collab-mcp` Implementation Plan & Cross-Device Context

This document defines the architecture, implementation phases, and device-compatibility setup for building **`collab-mcp`**—a multi-platform MCP hub that connects multiple AI clients across compatible devices to shared local tools with single-writer locking, audit logging, and a shared discussion board.

---

## 1. Target Repository Structure

```text
collab-mcp/
├── README.md
├── MULTI_PLATFORM_MCP_GUIDE.md
├── TUNNEL_ARCHITECTURE_AND_SECURITY.md
├── IMPLEMENTATION_PLAN.md
├── discussion.txt
├── pyproject.toml                  # Python package & dependencies (mcp, pydantic, uvicorn/starlette)
├── config/
│   ├── clients.example.json        # Client identities, roles (writer/reader), & auth tokens
│   └── backends.example.json       # Backend adapters (blender TCP, generic stdio MCP, sqlite, etc.)
└── src/
    └── collab_mcp/
        ├── __init__.py
        ├── server.py               # FastMCP server exposing board_*, lock_*, activity_tail, proxy_*
        ├── board.py                # Thread-safe discussion.txt parser, append, & read-receipts
        ├── locks.py                # Single-writer mutex + lease TTL + owner verification
        ├── audit.py                # Structured activity.jsonl & activity.log writer/reader
        ├── security.py             # Bearer/OAuth token check, RBAC (reader vs writer), path sandbox
        └── adapters/
            ├── base.py             # Abstract backend adapter interface
            ├── tcp_json.py         # Generic TCP JSON adapter (supports Blender 127.0.0.1:9876)
            └── stdio_proxy.py      # Wraps any existing 1:1 stdio MCP server for multi-agent sharing
```

---

## 2. Implementation Phases

### Phase 1 — Core Coordination MCP (Implemented & Verified)
- **Tools (`src/collab_mcp/server.py`):** `board_read`, `board_post`, `board_receipt`, `lock_acquire`, `lock_release`, `lock_status`, and `activity_tail`.
- **Transport:** `stdio` (implemented and verified via `build_server()` + tool-level tests + `examples/local_handoff.py`). `Streamable HTTP` is configured in `server.py` CLI flags but remains **unverified end-to-end** until Phase 3.

### Phase 2 — Pluggable Backend Adapters & Role Gating (Implemented & Verified)
- **`BackendAdapter` Protocol (`src/collab_mcp/adapters/base.py`):** `list_tools() -> list[ToolSpec]` (`READ_ONLY` vs `MUTATING` declared at startup) and `call_tool(name, arguments)`.
- **`tcp_json` Adapter (`src/collab_mcp/adapters/tcp_json.py`):** Serialized JSON-over-TCP client wired through `server.py` with TOCTOU-safe writer lease guards (`begin_mutation` / `end_mutation` + deferred release).
- **`stdio_proxy` Adapter (`src/collab_mcp/adapters/stdio_proxy.py`):** Manages one persistent `stdio` MCP child per configured backend, verifies manifest tools at startup, namespaces exposed names, and cleans up idempotently on shutdown/startup failure.
- **`backends.json` Loader (`src/collab_mcp/config_loader.py`):** Unified Pydantic-validated config for both `tcp_json` and `stdio_proxy` (`--backends`). Supports flat top-level `input_schema` (`string`, `integer`, `number`, `boolean`, `array`, `object`, `required`, `default`).

### Phase 3 — Local Streamable HTTP (Slice 1 Verified) & Cross-Device Rollout (Slice 2 Planned)
- **Slice 1 (Implemented & Verified):** Local `Streamable HTTP` (`127.0.0.1`) CLI server verified end-to-end with two simultaneous MCP clients sharing one backend, board, writer lease, and `activity.jsonl` across repeated rounds (`test_phase3_local_streamable_http_two_client_interop`).
- **Slice 2 (Planned / Unverified):** HTTP Bearer/OAuth middleware, LAN/mesh access (Tailscale / WireGuard / SSH), and cloud HTTPS reverse tunnels.

---

## 3. Running on Compatible Devices (Quick Matrix)

| Device / OS | How It Runs `collab-mcp` | Recommended Transport |
| :--- | :--- | :--- |
| **Windows / macOS / Linux (Host PC)** | Python 3.11+ (`uv run collab-mcp` or `python -m collab_mcp`) | `stdio` (local) + `Streamable HTTP` (`127.0.0.1:8765`) |
| **Second Laptop / Tablet / Dev Box** | Connects as a client over Tailscale / SSH tunnel (no local install needed) | `Streamable HTTP` (`https://...` or `http://100.x.y.z:8765/mcp`) |
| **Docker / Headless Server** | Runs `collab-mcp` container alongside a DB/build/API backend | `Streamable HTTP` (`0.0.0.0:8765` behind TLS proxy) |
| **Cloud Browser Client (ChatGPT)** | Connects to HTTPS tunnel URL with Bearer/OAuth credentials | `Streamable HTTP` over HTTPS |

---

## 4. Verification Plan
1. **Unit tests:** Concurrent `board_post` calls, `lock_acquire` contention + TTL expiry, and `reader` vs `writer` tool rejection.
2. **Multi-client smoke test:** Connect two simultaneous clients (one `writer`, one `reader`) over `Streamable HTTP` + `stdio` and verify `activity.jsonl` attributes every call accurately.
