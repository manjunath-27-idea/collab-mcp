"""FastMCP server for multi-platform AI collaboration."""

from __future__ import annotations

import argparse
import inspect
import os
import threading
from pathlib import Path
from typing import Any

from mcp.server.fastmcp import FastMCP

from collab_mcp.adapters.base import BackendAdapter, ToolSpec
from collab_mcp.audit import AuditLogger
from collab_mcp.board import DiscussionBoard
from collab_mcp.config_loader import close_adapters, load_backends_from_file
from collab_mcp.locks import WriterLockManager
from collab_mcp.security import SecurityPolicy

_BUILTIN_TOOL_NAMES = frozenset(
    {
        "board_read",
        "board_post",
        "board_receipt",
        "lock_acquire",
        "lock_release",
        "lock_admin_reset",
        "lock_status",
        "activity_tail",
        "session_bootstrap",
    }
)

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})

_DEFAULT_PROTOCOL_SUMMARY = (
    "1) Call session_bootstrap/board_read on join. "
    "2) Acquire writer lock before mutating shared state; peers stay read-only. "
    "3) Post concise milestone/handoff notes with verified paths/results."
)

_JSON_TYPE_MAP: dict[str, type] = {
    "string": str,
    "integer": int,
    "number": float,
    "boolean": bool,
    "array": list,
    "object": dict,
}


def _build_tool_signature(input_schema: dict[str, Any], include_token: bool = False) -> inspect.Signature:
    """Build an inspect.Signature from a JSON Schema object plus `agent` (and optional `token`)."""
    props = input_schema.get("properties", {}) if isinstance(input_schema, dict) else {}
    required = set(input_schema.get("required", [])) if isinstance(input_schema, dict) else set()

    params: list[inspect.Parameter] = []
    optional_params: list[inspect.Parameter] = []
    for prop_name, prop_def in props.items():
        if prop_name in ("agent", "token"):
            raise ValueError(f"Backend input_schema cannot declare reserved parameter {prop_name!r}")
        py_type = _JSON_TYPE_MAP.get(prop_def.get("type", ""), Any) if isinstance(prop_def, dict) else Any
        if prop_name in required and "default" not in (prop_def or {}):
            params.append(
                inspect.Parameter(
                    prop_name,
                    kind=inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    annotation=py_type,
                )
            )
        else:
            default_val = prop_def.get("default", None) if isinstance(prop_def, dict) else None
            optional_params.append(
                inspect.Parameter(
                    prop_name,
                    kind=inspect.Parameter.POSITIONAL_OR_KEYWORD,
                    default=default_val,
                    annotation=py_type,
                )
            )

    params.extend(optional_params)
    params.append(
        inspect.Parameter(
            "agent",
            kind=inspect.Parameter.POSITIONAL_OR_KEYWORD,
            default="unknown",
            annotation=str,
        )
    )
    if include_token:
        params.append(
            inspect.Parameter(
                "token",
                kind=inspect.Parameter.POSITIONAL_OR_KEYWORD,
                default="",
                annotation=str,
            )
        )
    return inspect.Signature(parameters=params, return_annotation=dict[str, Any])


def build_server(
    workspace_root: Path,
    config_path: Path | None = None,
    adapters: list[BackendAdapter] | None = None,
    lock_manager: WriterLockManager | None = None,
) -> FastMCP:
    """Construct and configure the Collab MCP FastMCP instance."""
    board = DiscussionBoard(workspace_root / "discussion.txt")
    locks = lock_manager or WriterLockManager(lock_file=workspace_root / ".collab_lock.json")
    audit = AuditLogger(workspace_root)
    policy = (
        SecurityPolicy.from_config_file(workspace_root, config_path)
        if config_path is not None
        else SecurityPolicy(workspace_root=workspace_root)
    )
    dispatch_lock = threading.Lock()
    registered_names = set(_BUILTIN_TOOL_NAMES)

    mcp = FastMCP("collab-mcp")

    @mcp.tool()
    def board_read(tail: int = 50, client: str = "unknown", token: str = "") -> str:
        """Read the latest complete entries (at least `tail` lines) from discussion.txt."""
        if policy.auth_enabled:
            policy.authenticate(client, token or None)
        res = board.read_tail(tail=tail)
        audit.record(client=client, tool="board_read", status="ok", detail=f"tail={tail}")
        return res

    @mcp.tool()
    def board_post(agent: str, msg_id: str, body: str, priority: str = "P1", token: str = "") -> str:
        """Post a formatted [AGENT][MSG ID][PRIORITY] message to discussion.txt."""
        if policy.auth_enabled:
            policy.authenticate(agent, token or None)
        tag = board.post(agent=agent, msg_id=msg_id, body=body, priority=priority)
        audit.record(client=agent, tool="board_post", status="ok", detail=tag)
        return tag

    @mcp.tool()
    def board_receipt(agent: str, msg_id: str, status: str = "ACTIVE", token: str = "") -> str:
        """Post a [AGENT][READ <MSG-ID>][ACTIVE] receipt to discussion.txt."""
        if policy.auth_enabled:
            policy.authenticate(agent, token or None)
        line = board.post_receipt(agent=agent, msg_id=msg_id, status=status)
        audit.record(client=agent, tool="board_receipt", status="ok", detail=line)
        return line

    @mcp.tool()
    def lock_acquire(agent: str, ttl_seconds: int = 300, token: str = "") -> dict:
        """Acquire or renew the single-writer lease (requires writer role when configured)."""
        try:
            if policy.auth_enabled:
                policy.require_writer(agent, token or None)
            res = locks.acquire(agent=agent, ttl_seconds=ttl_seconds)
            audit.record(client=agent, tool="lock_acquire", status="ok" if res["granted"] else "denied")
            return res
        except (PermissionError, ValueError) as exc:
            audit.record(client=agent, tool="lock_acquire", status="forbidden", detail=str(exc))
            return {"granted": False, "reason": str(exc)}

    @mcp.tool()
    def lock_release(agent: str, token: str = "") -> dict:
        """Release the single-writer lease held by `agent`."""
        try:
            if policy.auth_enabled:
                policy.require_writer(agent, token or None)
            res = locks.release(agent=agent)
            status = "ok" if res["released"] else ("deferred" if res.get("deferred") else "denied")
            audit.record(client=agent, tool="lock_release", status=status)
            return res
        except PermissionError as exc:
            audit.record(client=agent, tool="lock_release", status="forbidden", detail=str(exc))
            return {"released": False, "reason": str(exc)}

    @mcp.tool()
    def lock_admin_reset(agent: str, token: str = "") -> dict:
        """Clear a tainted writer lock after verifying backend safety (requires admin role when configured)."""
        try:
            if policy.auth_enabled:
                policy.require_admin(agent, token or None)
            res = locks.admin_reset()
            audit.record(client=agent, tool="lock_admin_reset", status="ok" if res["reset"] else "denied")
            return res
        except PermissionError as exc:
            audit.record(client=agent, tool="lock_admin_reset", status="forbidden", detail=str(exc))
            return {"reset": False, "reason": str(exc)}

    @mcp.tool()
    def lock_status() -> dict:
        """Return the current single-writer lock state (not logged to activity.jsonl to avoid poll noise)."""
        return locks.status()

    @mcp.tool()
    def activity_tail(
        limit: int = 30,
        client: str | None = None,
        caller: str = "unknown",
        token: str = "",
    ) -> list[dict]:
        """Return the most recent cross-agent audit entries (`board_*`, `lock_*`, backend calls)."""
        if policy.auth_enabled:
            policy.authenticate(caller, token or None)
        return audit.tail(limit=limit, client=client)

    @mcp.tool()
    def session_bootstrap(
        agent: str = "unknown",
        tail: int = 20,
        activity_limit: int = 10,
        token: str = "",
    ) -> dict[str, Any]:
        """One-call recovery snapshot (`tail` 1..500, `activity_limit` 1..200; logged after snapshot)."""
        if policy.auth_enabled:
            policy.authenticate(agent, token or None)
        if tail <= 0 or tail > 500:
            raise ValueError("tail must be between 1 and 500")
        if activity_limit <= 0 or activity_limit > 200:
            raise ValueError("activity_limit must be between 1 and 200")
        rules_file = workspace_root / "RULES.md"
        has_rules = rules_file.exists()
        board_tail = board.read_tail(tail=tail)
        goal_defined = has_rules or bool(board_tail.strip())

        rules_text = (
            rules_file.read_text(encoding="utf-8").strip()
            if has_rules
            else _DEFAULT_PROTOCOL_SUMMARY
        )
        next_action = (
            "Observe goal/rules and board_tail; acquire writer lock before mutating shared state."
            if goal_defined
            else "No project goal or plan is defined yet. Ask the user for the goal/plan before acquiring the writer lock or mutating shared state."
        )
        snapshot = {
            "goal_defined": goal_defined,
            "next_action": next_action,
            "rules_and_goal": rules_text,
            "lock_status": locks.status(),
            "board_tail": board_tail,
            "recent_activity": audit.tail(limit=activity_limit),
        }
        audit.record(client=agent, tool="session_bootstrap", status="ok", detail=f"tail={tail}")
        return snapshot

    def _register_adapter_tool(adapter: BackendAdapter, spec: ToolSpec) -> None:
        if spec.kind not in ("READ_ONLY", "MUTATING"):
            raise ValueError(f"Invalid operation kind {spec.kind!r} for tool {spec.name!r}")
        if spec.name in registered_names:
            raise ValueError(f"Duplicate or colliding tool name: {spec.name!r}")
        registered_names.add(spec.name)

        is_mutating = spec.kind == "MUTATING"
        sig = _build_tool_signature(spec.input_schema, include_token=True)

        def _dispatch(**kwargs: Any) -> dict[str, Any]:
            agent = str(kwargs.pop("agent", "unknown"))
            token = str(kwargs.pop("token", ""))
            backend_args = {k: v for k, v in kwargs.items() if v is not None}

            if is_mutating:
                try:
                    if policy.auth_enabled:
                        policy.require_writer(agent, token or None)
                    locks.begin_mutation(agent)
                except PermissionError as exc:
                    audit.record(client=agent, tool=spec.name, status="forbidden", detail=str(exc))
                    return {"status": "error", "error": str(exc)}
                try:
                    with dispatch_lock:
                        result = adapter.call_tool(spec.name, backend_args)
                    audit.record(client=agent, tool=spec.name, status="ok", detail="mutating")
                    return result
                except ConnectionRefusedError as exc:
                    # Backend was unreachable before any mutation could be sent; do not taint lock.
                    audit.record(client=agent, tool=spec.name, status="error", detail=str(exc))
                    return {"status": "error", "error": str(exc)}
                except Exception as exc:
                    # Any unconfirmed failure/drop/timeout during a mutation taints the lock
                    # until an admin verifies the backend and runs lock_admin_reset.
                    locks.mark_tainted(f"{spec.name} unconfirmed failure for {agent}: {exc}")
                    audit.record(client=agent, tool=spec.name, status="error", detail=str(exc))
                    return {"status": "error", "error": str(exc)}
                finally:
                    locks.end_mutation()

            try:
                if policy.auth_enabled:
                    policy.authenticate(agent, token or None)
                with dispatch_lock:
                    result = adapter.call_tool(spec.name, backend_args)
                audit.record(client=agent, tool=spec.name, status="ok", detail="read_only")
                return result
            except PermissionError as exc:
                audit.record(client=agent, tool=spec.name, status="forbidden", detail=str(exc))
                return {"status": "error", "error": str(exc)}
            except Exception as exc:
                audit.record(client=agent, tool=spec.name, status="error", detail=str(exc))
                return {"status": "error", "error": str(exc)}

        _dispatch.__name__ = spec.name
        _dispatch.__doc__ = f"[{spec.kind}] {spec.description}"
        _dispatch.__signature__ = sig  # type: ignore[attr-defined]
        _dispatch.__annotations__ = {
            p.name: p.annotation for p in sig.parameters.values()
        } | {"return": dict[str, Any]}
        mcp.tool(name=spec.name, description=_dispatch.__doc__)(_dispatch)

    for adapter in adapters or []:
        for spec in adapter.list_tools():
            _register_adapter_tool(adapter, spec)

    return mcp


def main() -> None:
    parser = argparse.ArgumentParser(description="Run the collab-mcp server.")
    parser.add_argument(
        "--workspace",
        type=Path,
        default=Path(os.environ.get("COLLAB_MCP_WORKSPACE", ".")),
        help="Workspace directory holding discussion.txt and activity.jsonl",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=None,
        help="Path to clients.json for RBAC and token verification",
    )
    parser.add_argument(
        "--allow-unauthenticated",
        action="store_true",
        help="Explicitly allow running without --config (local dev only)",
    )
    parser.add_argument(
        "--backends",
        type=Path,
        default=None,
        help="Optional path to backends.json for configuring backend adapters",
    )
    parser.add_argument(
        "--transport",
        choices=["stdio", "streamable-http"],
        default="stdio",
        help="MCP transport mode (default: stdio)",
    )
    parser.add_argument("--host", default="127.0.0.1", help="HTTP bind host (loopback only)")
    parser.add_argument("--port", type=int, default=8765, help="HTTP bind port (default: 8765)")
    parser.add_argument(
        "--admin-reset",
        action="store_true",
        help="Locally clear a tainted writer lock in --workspace and exit (no AI chat token needed)",
    )
    args = parser.parse_args()

    if args.admin_reset:
        import json as _json

        locks = WriterLockManager(lock_file=args.workspace.resolve() / ".collab_lock.json")
        print(_json.dumps(locks.admin_reset(), indent=2))
        return

    if args.config is None and not args.allow_unauthenticated:
        parser.error("--config is required unless --allow-unauthenticated is explicitly set")
    if args.transport == "streamable-http" and args.host not in _LOOPBACK_HOSTS:
        parser.error(f"Non-loopback host {args.host!r} is refused until HTTP transport auth is implemented")

    loaded_adapters = load_backends_from_file(args.backends) if args.backends else []
    try:
        server = build_server(
            workspace_root=args.workspace.resolve(),
            config_path=args.config,
            adapters=loaded_adapters,
        )
        if args.transport == "streamable-http":
            server.settings.host = args.host
            server.settings.port = args.port
            server.run(transport="streamable-http")
        else:
            server.run(transport="stdio")
    finally:
        close_adapters(loaded_adapters)


if __name__ == "__main__":
    main()
