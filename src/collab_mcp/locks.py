"""Single-writer mutex, TTL lease manager, and uncertain-timeout taint guard."""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Callable

MAX_TTL_SECONDS = 3600


@dataclass
class LockState:
    """Snapshot of the active writer lock."""

    holder: str | None
    acquired_at: float | None
    expires_at: float | None

    def to_dict(
        self,
        now: float,
        in_flight: int = 0,
        tainted: bool = False,
        taint_reason: str | None = None,
    ) -> dict:
        if self.holder is None or self.expires_at is None:
            return {
                "locked": False,
                "holder": None,
                "in_flight": 0,
                "remaining_seconds": 0.0,
                "tainted": tainted,
                "taint_reason": taint_reason,
            }
        remaining = max(0.0, round(self.expires_at - now, 3))
        active = remaining > 0.0 or in_flight > 0
        return {
            "locked": active,
            "holder": self.holder if active else None,
            "in_flight": in_flight,
            "remaining_seconds": remaining,
            "tainted": tainted,
            "taint_reason": taint_reason,
        }


class WriterLockManager:
    """Enforces a single active writer with bounded TTL, in-flight pinning, and timeout tainting."""

    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._mutex = threading.Lock()
        self._state = LockState(holder=None, acquired_at=None, expires_at=None)
        self._in_flight = 0
        self._release_pending = False
        self._tainted = False
        self._taint_reason: str | None = None

    def _clear_if_done(self, now: float) -> None:
        if self._in_flight > 0 or self._state.expires_at is None:
            return
        if self._release_pending or now >= self._state.expires_at:
            self._state = LockState(holder=None, acquired_at=None, expires_at=None)
            self._release_pending = False

    def acquire(self, agent: str, ttl_seconds: int = 300) -> dict:
        """Acquire or renew the writer lock for `agent`."""
        clean_agent = agent.strip().upper()
        if not clean_agent:
            raise ValueError("agent must be non-empty")
        if ttl_seconds <= 0 or ttl_seconds > MAX_TTL_SECONDS:
            raise ValueError(f"ttl_seconds must be between 1 and {MAX_TTL_SECONDS}")

        with self._mutex:
            now = self._clock()
            self._clear_if_done(now)
            if self._tainted:
                return {
                    "granted": False,
                    "reason": f"Writer lock tainted ({self._taint_reason}); admin reset required",
                    **self._state.to_dict(now, self._in_flight, self._tainted, self._taint_reason),
                }
            if self._state.holder is not None and self._state.holder != clean_agent:
                return {
                    "granted": False,
                    "reason": f"Writer lock held by {self._state.holder}",
                    **self._state.to_dict(now, self._in_flight, self._tainted, self._taint_reason),
                }
            self._release_pending = False
            self._state = LockState(
                holder=clean_agent,
                acquired_at=now,
                expires_at=now + ttl_seconds,
            )
            return {"granted": True, **self._state.to_dict(now, self._in_flight, self._tainted, self._taint_reason)}

    def begin_mutation(self, agent: str) -> None:
        """Atomically verify active lease for `agent` and pin it until `end_mutation`."""
        clean_agent = agent.strip().upper()
        with self._mutex:
            now = self._clock()
            self._clear_if_done(now)
            if self._tainted:
                raise PermissionError(f"Writer lock tainted ({self._taint_reason}); admin reset required")
            if self._state.holder is None or self._state.expires_at is None or now >= self._state.expires_at:
                raise PermissionError(f"No active writer lease for {clean_agent}")
            if self._state.holder != clean_agent:
                raise PermissionError(f"Writer lock held by {self._state.holder}, not {clean_agent}")
            if self._release_pending:
                raise PermissionError(f"Release pending for {clean_agent}; no new mutations accepted")
            self._in_flight += 1

    def end_mutation(self) -> None:
        """Release the in-flight mutation pin and clear the lease if released or expired."""
        with self._mutex:
            if self._in_flight > 0:
                self._in_flight -= 1
            self._clear_if_done(self._clock())

    def mark_tainted(self, reason: str) -> dict:
        """Block all new writes after an uncertain backend timeout until admin reset."""
        with self._mutex:
            now = self._clock()
            self._tainted = True
            self._taint_reason = reason.strip() or "Uncertain backend timeout"
            return self._state.to_dict(now, self._in_flight, self._tainted, self._taint_reason)

    def admin_reset(self) -> dict:
        """Clear lock and taint state after verifying backend safety."""
        with self._mutex:
            now = self._clock()
            if self._in_flight > 0:
                return {
                    "reset": False,
                    "reason": f"Mutation in flight ({self._in_flight}); wait for completion",
                    **self._state.to_dict(now, self._in_flight, self._tainted, self._taint_reason),
                }
            self._tainted = False
            self._taint_reason = None
            self._release_pending = False
            self._state = LockState(holder=None, acquired_at=None, expires_at=None)
            return {"reset": True, **self._state.to_dict(now, self._in_flight, self._tainted, self._taint_reason)}

    def release(self, agent: str) -> dict:
        """Release the writer lock if held by `agent` (deferred if a mutation is in flight)."""
        clean_agent = agent.strip().upper()
        with self._mutex:
            now = self._clock()
            self._clear_if_done(now)
            if self._state.holder is None:
                return {
                    "released": True,
                    "reason": "No active lock",
                    **self._state.to_dict(now, self._in_flight, self._tainted, self._taint_reason),
                }
            if self._state.holder != clean_agent:
                return {
                    "released": False,
                    "reason": f"Lock held by {self._state.holder}, not {clean_agent}",
                    **self._state.to_dict(now, self._in_flight, self._tainted, self._taint_reason),
                }
            if self._in_flight > 0:
                self._release_pending = True
                return {
                    "released": False,
                    "deferred": True,
                    "reason": f"Mutation in flight ({self._in_flight}); release deferred until completion",
                    **self._state.to_dict(now, self._in_flight, self._tainted, self._taint_reason),
                }
            self._state = LockState(holder=None, acquired_at=None, expires_at=None)
            self._release_pending = False
            return {"released": True, **self._state.to_dict(now, self._in_flight, self._tainted, self._taint_reason)}

    def status(self) -> dict:
        """Return current writer lock status."""
        with self._mutex:
            now = self._clock()
            self._clear_if_done(now)
            return self._state.to_dict(now, self._in_flight, self._tainted, self._taint_reason)
