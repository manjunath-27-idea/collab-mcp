"""Generic TCP JSON backend adapter (e.g. Blender MCP addon on 127.0.0.1:9876)."""

from __future__ import annotations

import json
import socket
import threading
from typing import Any

from collab_mcp.adapters.base import ToolSpec


class TcpJsonAdapter:
    """Thread-safe serialized JSON-over-TCP adapter implementing BackendAdapter."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 9876,
        timeout: float = 30.0,
        tools: list[ToolSpec] | None = None,
    ) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self._tools = list(tools or [])
        self._tool_map = {t.name: t for t in self._tools}
        self._lock = threading.Lock()

    def list_tools(self) -> list[ToolSpec]:
        """Return the declared tools exposed by this TCP backend."""
        return list(self._tools)

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Dispatch a declared tool call as a serialized JSON command."""
        if name not in self._tool_map:
            raise KeyError(f"Unknown backend tool: {name}")
        return self._send({"type": name, "params": arguments})

    def _send(self, payload: dict[str, Any]) -> dict[str, Any]:
        """Send one JSON command and return the parsed JSON response."""
        raw_req = json.dumps(payload).encode("utf-8")
        with self._lock:
            with socket.create_connection((self.host, self.port), timeout=self.timeout) as sock:
                sock.settimeout(self.timeout)
                sock.sendall(raw_req)
                chunks: list[bytes] = []
                while True:
                    try:
                        data = sock.recv(65536)
                    except socket.timeout as exc:
                        raise TimeoutError(
                            f"TCP backend {self.host}:{self.port} timed out after {self.timeout}s"
                        ) from exc
                    if not data:
                        break
                    chunks.append(data)
                    raw = b"".join(chunks)
                    try:
                        parsed = json.loads(raw.decode("utf-8"))
                        if not isinstance(parsed, dict):
                            raise RuntimeError(f"Expected JSON object from {self.host}:{self.port}")
                        return parsed
                    except UnicodeDecodeError:
                        continue
                    except json.JSONDecodeError:
                        continue
        raise RuntimeError(f"Incomplete or empty JSON response from {self.host}:{self.port}")
