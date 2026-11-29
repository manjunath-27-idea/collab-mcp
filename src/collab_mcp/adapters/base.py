"""Backend adapter protocol and tool specification for collab-mcp."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol

OperationKind = Literal["READ_ONLY", "MUTATING"]


@dataclass(frozen=True)
class ToolSpec:
    """Declarative metadata for a backend tool exposed through collab-mcp."""

    name: str
    description: str
    kind: OperationKind
    input_schema: dict[str, Any] = field(default_factory=dict)


class BackendAdapter(Protocol):
    """Protocol implemented by pluggable backend adapters."""

    def list_tools(self) -> list[ToolSpec]:
        """Return the tools exposed by this adapter."""
        ...

    def call_tool(self, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Execute a declared tool and return a JSON-serializable result."""
        ...
