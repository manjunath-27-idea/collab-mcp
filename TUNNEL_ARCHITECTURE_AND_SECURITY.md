# Tunnel Architecture, Payloads & Security Protocols (Visual Guide)

This document explains **how the tunnel actually exists**, **what can pass through it**, and **what security protocols protect it** across local and cross-device setups.

---

## 1. How Does the Tunnel Exist?

A "tunnel" in this project is **not magic**—it is a local **TCP/HTTP relay process** sitting between multiple AI clients and a single backend app (like Blender on `127.0.0.1:9876`) that normally only expects one caller at a time.

### A. Current Local Loopback Tunnel (`tunnel.py`)
Today, `tunnel.py` opens **three separate local TCP ports** on `127.0.0.1` (loopback—reachable only on your own PC) and funnels them through **one `threading.Lock()` mutex** into Blender's single listening port `9876`:

```mermaid
flowchart LR
    subgraph Clients["AI Clients on Same PC"]
        A["Antigravity<br/>127.0.0.1:9877"]
        C["ChatGPT Bridge<br/>127.0.0.1:9878"]
        K["Claude Desktop<br/>127.0.0.1:9879"]
    end

    subgraph Tunnel["tunnel.py (Localhost Relay)"]
        ID["Port-to-Client<br/>Identity Map"]
        MX["threading.Lock()<br/>(1 Request at a Time)"]
        LOG["activity.log &<br/>activity.jsonl"]
    end

    B["Target App (Blender)<br/>127.0.0.1:9876"]

    A --> ID
    C --> ID
    K --> ID
    ID --> MX
    MX -->|"Serialized JSON over TCP"| B
    B -->|"Response"| MX
    MX --> LOG
```

### B. Upgraded Cross-Device & Multi-Platform Tunnel (`collab-mcp`)
To support **other devices** (laptops, Linux servers, cloud AI web apps) and **other backends** (databases, `stdio` MCPs, CAD/3D apps), `collab-mcp` adds `Streamable HTTP` + encrypted transport options:

```mermaid
flowchart TB
    subgraph Local["Same PC (No Network Exposure)"]
        L1["Antigravity / Cursor / Claude<br/>(stdio or 127.0.0.1:8765)"]
    end

    subgraph PrivateNet["Compatible LAN / Remote Devices"]
        R1["Second Laptop / Dev Box<br/>(Tailscale / WireGuard / SSH Tunnel)"]
    end

    subgraph Cloud["Cloud AI Clients (e.g. ChatGPT Web)"]
        C1["Cloud Client<br/>(HTTPS Reverse Tunnel + OAuth/Bearer)"]
    end

    subgraph Hub["collab-mcp Hub (127.0.0.1:8765)"]
        AUTH["Auth & RBAC<br/>(Token -> Reader / Writer)"]
        LOCK["Single-Writer<br/>Mutex + TTL Lease"]
        BOARD["Shared Board<br/>(discussion.txt)"]
        AUDIT["Audit Log<br/>(activity.jsonl)"]
    end

    subgraph Backends["Pluggable Backends"]
        B1["Blender TCP (9876)"]
        B2["Any stdio MCP Server"]
        B3["DB / Browser / Hardware"]
    end

    L1 --> AUTH
    R1 -->|"Encrypted Mesh / SSH"| AUTH
    C1 -->|"TLS 1.3 + Bearer/OAuth"| AUTH
    AUTH --> LOCK
    AUTH --> BOARD
    LOCK --> B1
    LOCK --> B2
    LOCK --> B3
    LOCK --> AUDIT
```

---

## 2. What Can Pass Through the Tunnel?

Anything encoded as **JSON-RPC / MCP messages** or **structured JSON commands** can pass through, organized into four traffic lanes:

```mermaid
flowchart LR
    IN["Incoming Client Request"] --> CLASS{"Payload Type"}
    CLASS -->|"1. Read-Only Queries"| RO["Scene info, DB SELECT,<br/>file reads, screenshot metadata"]
    CLASS -->|"2. Mutating Commands"| WR["execute_code, mesh edits,<br/>file writes, DB INSERT/UPDATE"]
    CLASS -->|"3. Coordination"| CO["board_read, board_post,<br/>board_receipt, lock_acquire/release"]
    CLASS -->|"4. Wrapped stdio MCP"| PX["Tools/Resources/Prompts from<br/>any 1:1 stdio MCP server"]

    RO -->|"Allowed for Readers & Writers"| EXEC["Execute & Log"]
    CO -->|"Allowed for All Authenticated Clients"| EXEC
    WR -->|"Requires Active Writer Lock + RBAC"| EXEC
    PX -->|"Routed by Tool Read/Write Policy"| EXEC
```

---

## 3. Security Protocols & Defense-in-Depth

Exposing local tools (especially `execute_code` or filesystem access) to multiple AIs or remote devices requires strict layered security:

```mermaid
flowchart TD
    S1["Layer 1: Network Binding<br/>Bind 127.0.0.1 only (never 0.0.0.0 without TLS + Auth)"]
    S2["Layer 2: Transport Encryption<br/>TLS 1.3 (HTTPS Tunnel) or WireGuard / Tailscale / SSH"]
    S3["Layer 3: Client Authentication<br/>OAuth 2.1 (PKCE) or Per-Client Bearer Token"]
    S4["Layer 4: Role-Based Access Control (RBAC)<br/>reader (inspect/QA only) vs writer (mutating tools)"]
    S5["Layer 5: Concurrency & Path Sandbox<br/>Single-Writer Lease (TTL) + Workspace Root Jail"]
    S6["Layer 6: Immutable Audit Trail<br/>Every call logged with timestamp, client ID, tool, & status"]

    S1 --> S2 --> S3 --> S4 --> S5 --> S6
```

### Security Rules by Deployment Mode

| Deployment Mode | Transport Security | Authentication | Tool Policy |
| :--- | :--- | :--- | :--- |
| **Localhost Only** (`127.0.0.1`) | OS loopback isolation (`stdio` or local TCP/HTTP) | Per-port or per-process client ID | 1 `writer` + N `reader`s |
| **Private Multi-Device** (LAN / Laptop) | **WireGuard / Tailscale** or **SSH `-L` tunnel** | Per-device Bearer token | 1 `writer` + N `reader`s |
| **Cloud / Internet-Facing** (ChatGPT) | **TLS 1.3** via Cloudflare Tunnel / Caddy / ngrok | **OAuth 2.1** or high-entropy Bearer token | **Strict allowlist** (prefer `reader` + `board_*`; block arbitrary shell/code exec unless explicitly approved) |
