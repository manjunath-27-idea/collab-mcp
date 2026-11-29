"""Client RBAC policy, token verification, and workspace path sandboxing."""

from __future__ import annotations

import hmac
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

Role = Literal["reader", "writer", "admin"]


@dataclass(frozen=True)
class ClientIdentity:
    """Authenticated client metadata."""

    client_id: str
    role: Role


class SecurityPolicy:
    """Loads client roles/tokens and enforces RBAC and path boundaries."""

    def __init__(self, workspace_root: Path, clients: dict[str, tuple[Role, str]] | None = None) -> None:
        self.workspace_root = workspace_root.resolve()
        self._clients = clients or {}

    @property
    def auth_enabled(self) -> bool:
        return bool(self._clients)

    @classmethod
    def from_config_file(cls, workspace_root: Path, config_path: Path) -> "SecurityPolicy":
        """Load client identities from a JSON config file; fail on missing file or empty tokens."""
        if not config_path.exists():
            raise FileNotFoundError(f"Client config file not found: {config_path}")
        raw = json.loads(config_path.read_text(encoding="utf-8"))
        raw_clients = raw.get("clients")
        if not isinstance(raw_clients, dict) or not raw_clients:
            raise ValueError(f"Client config {config_path} must define a non-empty 'clients' object")

        clients: dict[str, tuple[Role, str]] = {}
        for cid, info in raw_clients.items():
            if not isinstance(info, dict):
                raise ValueError(f"Invalid client entry for {cid!r}")
            role = info.get("role", "reader")
            if role not in ("reader", "writer", "admin"):
                raise ValueError(f"Invalid role {role!r} for client {cid!r}")
            token = info.get("token", "")
            if not isinstance(token, str) or not token.strip():
                raise ValueError(f"Client {cid!r} must have a non-empty token")
            clients[cid.strip().lower()] = (role, token)
        return cls(workspace_root=workspace_root, clients=clients)

    def authenticate(self, client_id: str, token: str | None = None) -> ClientIdentity:
        """Verify client identity and return its RBAC role."""
        cid = client_id.strip().lower()
        if not self._clients:
            return ClientIdentity(client_id=cid, role="reader")
        if cid not in self._clients:
            raise PermissionError(f"Unknown client: {cid}")
        role, expected_token = self._clients[cid]
        if not token or not hmac.compare_digest(token, expected_token):
            raise PermissionError(f"Invalid or missing token for client: {cid}")
        return ClientIdentity(client_id=cid, role=role)

    def require_writer(self, client_id: str, token: str | None = None) -> ClientIdentity:
        """Ensure the caller is authenticated with the `writer` or `admin` role."""
        identity = self.authenticate(client_id, token)
        if identity.role not in ("writer", "admin"):
            raise PermissionError(f"Client {identity.client_id!r} has role {identity.role!r}; writer required")
        return identity

    def require_admin(self, client_id: str, token: str | None = None) -> ClientIdentity:
        """Ensure the caller is authenticated with the `admin` role."""
        identity = self.authenticate(client_id, token)
        if identity.role != "admin":
            raise PermissionError(f"Client {identity.client_id!r} has role {identity.role!r}; admin required")
        return identity

    def resolve_safe_path(self, relative_path: str) -> Path:
        """Resolve a path strictly inside `workspace_root`."""
        candidate = (self.workspace_root / relative_path).resolve()
        if candidate != self.workspace_root and self.workspace_root not in candidate.parents:
            raise PermissionError(f"Path escapes workspace root: {relative_path}")
        return candidate
