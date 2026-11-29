"""Minimal local example showing a board handoff and writer lock lifecycle."""

from __future__ import annotations

import asyncio
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from collab_mcp.server import build_server


async def main() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        workspace = Path(tmp)
        server = build_server(workspace_root=workspace)

        # 1. Writer acquires lock, posts handoff message, and releases lock.
        print("Acquire:", await server.call_tool("lock_acquire", {"agent": "antigravity", "ttl_seconds": 60}))
        print(
            "Post:",
            await server.call_tool(
                "board_post",
                {"agent": "antigravity", "msg_id": "M-001", "body": "Built Phase 1; ready for review."},
            ),
        )
        print("Release:", await server.call_tool("lock_release", {"agent": "antigravity"}))

        # 2. Peer reader reads board, posts receipt, and checks audit log.
        print("Board:", await server.call_tool("board_read", {"tail": 10, "client": "chatgpt"}))
        print("Receipt:", await server.call_tool("board_receipt", {"agent": "chatgpt", "msg_id": "M-001"}))
        print("Audit:", await server.call_tool("activity_tail", {"limit": 10}))


if __name__ == "__main__":
    asyncio.run(main())
