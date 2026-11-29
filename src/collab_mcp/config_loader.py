"""Validated backends.json configuration loader for collab-mcp."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Annotated, Any, Literal, Union

from pydantic import BaseModel, Field, field_validator

from collab_mcp.adapters.base import BackendAdapter, OperationKind, ToolSpec
from collab_mcp.adapters.stdio_proxy import StdioProxyAdapter
from collab_mcp.adapters.tcp_json import TcpJsonAdapter


class ToolConfig(BaseModel):
    """Schema for one declared backend tool in backends.json."""

    name: str = Field(min_length=1)
    upstream_name: str | None = None
    description: str = Field(min_length=1)
    kind: OperationKind
    input_schema: dict[str, Any] = Field(default_factory=dict)

    @field_validator("name")
    @classmethod
    def _strip_name(cls, v: str) -> str:
        clean = v.strip()
        if not clean:
            raise ValueError("tool name must be non-empty")
        return clean


class TcpBackendConfig(BaseModel):
    """Schema for a TCP JSON backend entry in backends.json."""

    type: Literal["tcp_json"]
    host: str = "127.0.0.1"
    port: int = Field(ge=1, le=65535)
    timeout: float = Field(default=30.0, gt=0.0)
    tools: list[ToolConfig] = Field(min_length=1)


class StdioBackendConfig(BaseModel):
    """Schema for a managed stdio MCP child backend entry in backends.json."""

    type: Literal["stdio_proxy"]
    id: str = Field(min_length=1)
    command: str = Field(min_length=1)
    args: list[str] = Field(default_factory=list)
    env: dict[str, str] | None = None
    startup_timeout: float = Field(default=15.0, gt=0.0)
    shutdown_timeout: float = Field(default=5.0, gt=0.0)
    call_timeout: float = Field(default=30.0, gt=0.0)
    tools: list[ToolConfig] = Field(min_length=1)


BackendConfig = Annotated[Union[TcpBackendConfig, StdioBackendConfig], Field(discriminator="type")]


class BackendsFileConfig(BaseModel):
    """Top-level backends.json schema."""

    backends: list[BackendConfig] = Field(default_factory=list)


def close_adapters(adapters: list[BackendAdapter]) -> None:
    """Close any adapters that expose a close() lifecycle method."""
    for adapter in adapters:
        closer = getattr(adapter, "close", None)
        if callable(closer):
            closer()


def load_backends_from_file(config_path: Path) -> list[BackendAdapter]:
    """Load, validate, and start configured backend adapters from a JSON config file."""
    raw = json.loads(config_path.read_text(encoding="utf-8"))
    parsed = BackendsFileConfig.model_validate(raw)

    adapters: list[BackendAdapter] = []
    try:
        for entry in parsed.backends:
            if isinstance(entry, TcpBackendConfig):
                specs = [
                    ToolSpec(
                        name=t.name,
                        description=t.description,
                        kind=t.kind,
                        input_schema=t.input_schema,
                    )
                    for t in entry.tools
                ]
                adapters.append(
                    TcpJsonAdapter(
                        host=entry.host,
                        port=entry.port,
                        timeout=entry.timeout,
                        tools=specs,
                    )
                )
            else:
                specs = []
                upstream_map: dict[str, str] = {}
                for t in entry.tools:
                    up_name = t.upstream_name or t.name
                    exposed_name = f"{entry.id}_{t.name}" if not t.name.startswith(f"{entry.id}_") else t.name
                    specs.append(
                        ToolSpec(
                            name=exposed_name,
                            description=t.description,
                            kind=t.kind,
                            input_schema=t.input_schema,
                        )
                    )
                    upstream_map[exposed_name] = up_name
                proxy = StdioProxyAdapter(
                    backend_id=entry.id,
                    command=entry.command,
                    args=entry.args,
                    env=entry.env,
                    tools=specs,
                    upstream_map=upstream_map,
                    startup_timeout=entry.startup_timeout,
                    shutdown_timeout=entry.shutdown_timeout,
                    call_timeout=entry.call_timeout,
                )
                proxy.start()
                adapters.append(proxy)
    except Exception:
        close_adapters(adapters)
        raise

    return adapters
