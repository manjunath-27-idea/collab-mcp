"""Managed stdio MCP child-process proxy adapter for collab-mcp."""

from __future__ import annotations

import asyncio
import concurrent.futures
import threading
from typing import Any

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from collab_mcp.adapters.base import ToolSpec


def _validate_manifest_schema(
    backend_id: str,
    spec: ToolSpec,
    upstream_schema: dict[str, Any] | None,
) -> None:
    """Verify declared ToolSpec.input_schema is compatible with the discovered upstream schema."""
    if not upstream_schema:
        return
    up_props = upstream_schema.get("properties", {}) if isinstance(upstream_schema, dict) else {}
    up_required = set(upstream_schema.get("required", [])) if isinstance(upstream_schema, dict) else set()
    decl_props = spec.input_schema.get("properties", {}) if isinstance(spec.input_schema, dict) else {}
    decl_required = set(spec.input_schema.get("required", [])) if isinstance(spec.input_schema, dict) else set()

    missing_required = sorted(up_required - set(decl_props.keys()))
    if missing_required:
        raise ValueError(
            f"Backend {backend_id!r} tool {spec.name!r} missing upstream required args: {missing_required}"
        )
    optional_required = sorted(
        arg
        for arg in up_required
        if arg not in decl_required and "default" not in (decl_props.get(arg) or {})
    )
    if optional_required:
        raise ValueError(
            f"Backend {backend_id!r} tool {spec.name!r} marks upstream required args as optional: {optional_required}"
        )
    if up_props:
        unknown_declared = sorted(set(decl_props.keys()) - set(up_props.keys()))
        if unknown_declared:
            raise ValueError(
                f"Backend {backend_id!r} tool {spec.name!r} declares unknown args: {unknown_declared}"
            )


class StdioProxyAdapter:
    """Wraps a single 1:1 stdio MCP server for multi-agent serialized sharing."""

    terminates_on_timeout = True

    def __init__(
        self,
        backend_id: str,
        command: str,
        args: list[str] | None = None,
        env: dict[str, str] | None = None,
        tools: list[ToolSpec] | None = None,
        upstream_map: dict[str, str] | None = None,
        startup_timeout: float = 15.0,
        shutdown_timeout: float = 5.0,
        call_timeout: float = 30.0,
    ) -> None:
        self.backend_id = backend_id.strip()
        self.command = command
        self.args = list(args or [])
        self.env = env
        self._tools = list(tools or [])
        self._tool_map = {t.name: t for t in self._tools}
        self._upstream_map = dict(upstream_map or {t.name: t.name for t in self._tools})
        self.startup_timeout = startup_timeout
        self.shutdown_timeout = shutdown_timeout
        self.call_timeout = call_timeout

        self._lifecycle_lock = threading.Lock()
        self._loop: asyncio.AbstractEventLoop | None = None
        self._thread: threading.Thread | None = None
        self._session: ClientSession | None = None
        self._main_task: asyncio.Task[None] | None = None
        self._stop_event: asyncio.Event | None = None
        self._ready_future: concurrent.futures.Future[None] | None = None
        self._closed = False
        self._started = False

    def start(self) -> None:
        """Spawn the child process, initialize the MCP session, and verify manifest tools."""
        with self._lifecycle_lock:
            if self._started:
                return
            if self._closed:
                raise RuntimeError(f"StdioProxyAdapter {self.backend_id!r} is already closed")

            self._ready_future = concurrent.futures.Future()
            self._thread = threading.Thread(
                target=self._run_loop,
                name=f"stdio-proxy-{self.backend_id}",
                daemon=True,
            )
            self._thread.start()

        try:
            self._ready_future.result(timeout=self.startup_timeout)
            with self._lifecycle_lock:
                if self._closed:
                    raise RuntimeError(f"StdioProxyAdapter {self.backend_id!r} closed during startup")
                self._started = True
        except Exception:
            self.close()
            raise

    def _run_loop(self) -> None:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        with self._lifecycle_lock:
            self._loop = loop
        try:
            loop.run_until_complete(self._run_main_task())
        finally:
            loop.close()

    async def _run_main_task(self) -> None:
        task = asyncio.current_task()
        with self._lifecycle_lock:
            self._main_task = task
            if self._closed:
                return
        await self._session_main()

    async def _session_main(self) -> None:
        assert self._ready_future is not None
        stop_event = asyncio.Event()
        with self._lifecycle_lock:
            self._stop_event = stop_event
            if self._closed:
                stop_event.set()
                return

        params = StdioServerParameters(command=self.command, args=self.args, env=self.env)

        try:
            async with stdio_client(params) as (read_stream, write_stream):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    discovered = await session.list_tools()
                    discovered_by_name = {t.name: t for t in discovered.tools}
                    missing = [
                        up_name
                        for up_name in self._upstream_map.values()
                        if up_name not in discovered_by_name
                    ]
                    if missing:
                        if not self._ready_future.done():
                            self._ready_future.set_exception(
                                ValueError(
                                    f"Backend {self.backend_id!r} missing declared upstream tools: {missing}"
                                )
                            )
                        return

                    try:
                        for exposed_name, up_name in self._upstream_map.items():
                            spec = self._tool_map[exposed_name]
                            up_tool = discovered_by_name[up_name]
                            _validate_manifest_schema(
                                self.backend_id,
                                spec,
                                getattr(up_tool, "inputSchema", None),
                            )
                    except ValueError as exc:
                        if not self._ready_future.done():
                            self._ready_future.set_exception(exc)
                        return

                    self._session = session
                    if not self._ready_future.done():
                        self._ready_future.set_result(None)
                    await stop_event.wait()
        except asyncio.CancelledError:
            if not self._ready_future.done():
                self._ready_future.set_exception(
                    RuntimeError(f"StdioProxyAdapter {self.backend_id!r} cancelled during startup")
                )
        except Exception as exc:
            if not self._ready_future.done():
                self._ready_future.set_exception(exc)
        finally:
            self._session = None

    def list_tools(self) -> list[ToolSpec]:
        """Return the declared tools exposed by this stdio backend."""
        return list(self._tools)

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Forward a declared tool call to the persistent child MCP session."""
        if name not in self._upstream_map:
            raise KeyError(f"Unknown backend tool: {name}")
        if self._closed or not self._started or self._loop is None or self._session is None:
            raise RuntimeError(f"StdioProxyAdapter {self.backend_id!r} is not running")

        upstream_name = self._upstream_map[name]
        fut = asyncio.run_coroutine_threadsafe(
            self._session.call_tool(upstream_name, arguments),
            self._loop,
        )
        try:
            result = fut.result(timeout=self.call_timeout)
        except concurrent.futures.TimeoutError as exc:
            # Terminate the stalled child session deterministically so no timed-out
            # mutation can outlive the caller's writer lease pin.
            fut.cancel()
            self.close()
            raise TimeoutError(
                f"Backend {self.backend_id!r} tool {name!r} timed out after {self.call_timeout}s; session closed"
            ) from exc

        texts = [getattr(item, "text", str(item)) for item in result.content]
        if result.isError:
            raise RuntimeError("; ".join(texts) or f"Upstream tool {upstream_name!r} failed")
        return {"tool": name, "upstream": upstream_name, "content": texts}

    def is_alive(self) -> bool:
        """Return True if the background session thread is still running."""
        thread = self._thread
        return thread is not None and thread.is_alive()

    def close(self) -> None:
        """Close the MCP session and child process deterministically (idempotent)."""
        with self._lifecycle_lock:
            if self._closed:
                return
            self._closed = True
            loop = self._loop
            stop_event = self._stop_event
            main_task = self._main_task
            thread = self._thread
            ready_future = self._ready_future

        if ready_future is not None and not ready_future.done():
            ready_future.set_exception(RuntimeError(f"StdioProxyAdapter {self.backend_id!r} closed"))

        if loop is not None and not loop.is_closed():
            if self._session is None and main_task is not None:
                # Still in startup/initialize: cancel immediately instead of waiting on stop_event.
                loop.call_soon_threadsafe(main_task.cancel)
            else:
                if stop_event is not None:
                    loop.call_soon_threadsafe(stop_event.set)
                if thread is not None and thread.is_alive():
                    thread.join(timeout=self.shutdown_timeout / 2)
                if thread is not None and thread.is_alive() and main_task is not None and not loop.is_closed():
                    loop.call_soon_threadsafe(main_task.cancel)

        if thread is not None and thread.is_alive():
            thread.join(timeout=self.shutdown_timeout)
