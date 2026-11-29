"""Single-writer mutex, TTL lease manager, atomic cross-process lockfile, and taint guard."""

from __future__ import annotations

import json
import os
import threading
import time
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Iterator

MAX_TTL_SECONDS = 3600


def _is_pid_alive(pid: int) -> bool:
    """Return True if an OS process with `pid` is currently running."""
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        kernel32 = ctypes.windll.kernel32
        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return False
        try:
            exit_code = ctypes.c_ulong()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return False
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


@contextmanager
def _cross_process_flock(mutex_path: Path) -> Iterator[None]:
    """Acquire an exclusive OS-level file lock across separate processes."""
    mutex_path.parent.mkdir(parents=True, exist_ok=True)
    with mutex_path.open("a+b") as fh:
        if os.name == "nt":
            import msvcrt

            fh.seek(0)
            while True:
                try:
                    msvcrt.locking(fh.fileno(), msvcrt.LK_LOCK, 1)
                    break
                except OSError:
                    time.sleep(0.01)
            try:
                yield
            finally:
                fh.seek(0)
                msvcrt.locking(fh.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl

            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
            try:
                yield
            finally:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)


@dataclass
class LockState:
    """Snapshot of the active writer lock."""

    holder: str | None = None
    acquired_at: float | None = None
    expires_at: float | None = None
    in_flight: int = 0
    owner_pid: int | None = None
    release_pending: bool = False
    tainted: bool = False
    taint_reason: str | None = None

    def to_dict(self, now: float) -> dict:
        if self.holder is None or self.expires_at is None:
            return {
                "locked": False,
                "holder": None,
                "in_flight": 0,
                "owner_pid": None,
                "remaining_seconds": 0.0,
                "tainted": self.tainted,
                "taint_reason": self.taint_reason,
            }
        remaining = max(0.0, round(self.expires_at - now, 3))
        active = remaining > 0.0 or self.in_flight > 0
        return {
            "locked": active,
            "holder": self.holder if active else None,
            "in_flight": self.in_flight,
            "owner_pid": self.owner_pid if active else None,
            "remaining_seconds": remaining,
            "tainted": self.tainted,
            "taint_reason": self.taint_reason,
        }


class WriterLockManager:
    """Enforces a single active writer (in-process or atomic cross-process via `lock_file`)."""

    def __init__(
        self,
        clock: Callable[[], float] | None = None,
        lock_file: Path | None = None,
        pid_alive_fn: Callable[[int], bool] | None = None,
    ) -> None:
        self._lock_file = lock_file
        self._clock = clock or (time.time if lock_file is not None else time.monotonic)
        self._pid_alive = pid_alive_fn or _is_pid_alive
        self._mutex = threading.Lock()
        self._state = LockState()

    @contextmanager
    def _locked_state(self) -> Iterator[LockState]:
        with self._mutex:
            if self._lock_file is None:
                yield self._state
                return
            flock_path = self._lock_file.with_suffix(".flock")
            with _cross_process_flock(flock_path):
                if self._lock_file.exists():
                    try:
                        raw = json.loads(self._lock_file.read_text(encoding="utf-8"))
                        if not isinstance(raw, dict):
                            raise ValueError("Lock file JSON must be an object")
                        state = LockState(**raw)
                    except Exception as exc:
                        # Fail closed: corrupt/unreadable lockfile taints the lock until admin reset.
                        state = LockState(
                            tainted=True,
                            taint_reason=f"Corrupt or unreadable lock file ({exc.__class__.__name__})",
                        )
                else:
                    state = LockState()

                yield state

                tmp_path = self._lock_file.with_suffix(".tmp")
                payload = json.dumps(
                    {
                        "holder": state.holder,
                        "acquired_at": state.acquired_at,
                        "expires_at": state.expires_at,
                        "in_flight": state.in_flight,
                        "owner_pid": state.owner_pid,
                        "release_pending": state.release_pending,
                        "tainted": state.tainted,
                        "taint_reason": state.taint_reason,
                    }
                )
                tmp_path.write_text(payload, encoding="utf-8")
                os.replace(tmp_path, self._lock_file)

    def _reconcile_state(self, state: LockState, now: float) -> None:
        """Detect dead owner PIDs during in-flight mutations and clear expired leases."""
        if state.in_flight > 0 and state.owner_pid is not None:
            if not self._pid_alive(state.owner_pid):
                dead_pid = state.owner_pid
                state.in_flight = 0
                state.owner_pid = None
                state.tainted = True
                state.taint_reason = f"Writer process {dead_pid} exited during in-flight mutation"
                state.holder = None
                state.acquired_at = None
                state.expires_at = None
                state.release_pending = False
                return

        if state.in_flight > 0 or state.expires_at is None:
            return
        if state.release_pending or now >= state.expires_at:
            state.holder = None
            state.acquired_at = None
            state.expires_at = None
            state.owner_pid = None
            state.release_pending = False

    def acquire(self, agent: str, ttl_seconds: int = 300) -> dict:
        """Acquire or renew the writer lock for `agent`."""
        clean_agent = agent.strip().upper()
        if not clean_agent:
            raise ValueError("agent must be non-empty")
        if ttl_seconds <= 0 or ttl_seconds > MAX_TTL_SECONDS:
            raise ValueError(f"ttl_seconds must be between 1 and {MAX_TTL_SECONDS}")

        with self._locked_state() as state:
            now = self._clock()
            self._reconcile_state(state, now)
            if state.tainted:
                return {
                    "granted": False,
                    "reason": f"Writer lock tainted ({state.taint_reason}); admin reset required",
                    **state.to_dict(now),
                }
            if state.holder is not None and state.holder != clean_agent:
                return {
                    "granted": False,
                    "reason": f"Writer lock held by {state.holder}",
                    **state.to_dict(now),
                }
            state.release_pending = False
            state.holder = clean_agent
            state.acquired_at = now
            state.expires_at = now + ttl_seconds
            return {"granted": True, **state.to_dict(now)}

    def begin_mutation(self, agent: str) -> None:
        """Atomically verify active lease for `agent` and pin it with current PID."""
        clean_agent = agent.strip().upper()
        with self._locked_state() as state:
            now = self._clock()
            self._reconcile_state(state, now)
            if state.tainted:
                raise PermissionError(f"Writer lock tainted ({state.taint_reason}); admin reset required")
            if state.holder is None or state.expires_at is None or now >= state.expires_at:
                raise PermissionError(f"No active writer lease for {clean_agent}")
            if state.holder != clean_agent:
                raise PermissionError(f"Writer lock held by {state.holder}, not {clean_agent}")
            if state.release_pending:
                raise PermissionError(f"Release pending for {clean_agent}; no new mutations accepted")
            if state.in_flight > 0:
                raise PermissionError(
                    f"Mutation already in flight for {state.holder} (pid={state.owner_pid})"
                )
            state.in_flight += 1
            state.owner_pid = os.getpid()

    def end_mutation(self) -> None:
        """Release the in-flight mutation pin and clear the lease if released or expired."""
        with self._locked_state() as state:
            if state.in_flight > 0:
                state.in_flight -= 1
            if state.in_flight == 0:
                state.owner_pid = None
            self._reconcile_state(state, self._clock())

    def mark_tainted(self, reason: str) -> dict:
        """Block all new writes after an uncertain backend failure/timeout until admin reset."""
        with self._locked_state() as state:
            now = self._clock()
            state.tainted = True
            state.taint_reason = reason.strip() or "Uncertain backend failure"
            return state.to_dict(now)

    def admin_reset(self) -> dict:
        """Clear a tainted lock only (never clears a healthy active lock)."""
        with self._locked_state() as state:
            now = self._clock()
            self._reconcile_state(state, now)
            if not state.tainted:
                return {
                    "reset": False,
                    "reason": "Lock is not tainted; admin reset only clears tainted locks",
                    **state.to_dict(now),
                }
            if state.in_flight > 0:
                return {
                    "reset": False,
                    "reason": f"Mutation in flight ({state.in_flight}); wait for completion",
                    **state.to_dict(now),
                }
            state.tainted = False
            state.taint_reason = None
            state.release_pending = False
            state.holder = None
            state.acquired_at = None
            state.expires_at = None
            state.owner_pid = None
            return {"reset": True, **state.to_dict(now)}

    def release(self, agent: str) -> dict:
        """Release the writer lock if held by `agent` (deferred if a mutation is in flight)."""
        clean_agent = agent.strip().upper()
        with self._locked_state() as state:
            now = self._clock()
            self._reconcile_state(state, now)
            if state.holder is None:
                return {"released": True, "reason": "No active lock", **state.to_dict(now)}
            if state.holder != clean_agent:
                return {
                    "released": False,
                    "reason": f"Lock held by {state.holder}, not {clean_agent}",
                    **state.to_dict(now),
                }
            if state.in_flight > 0:
                state.release_pending = True
                return {
                    "released": False,
                    "deferred": True,
                    "reason": f"Mutation in flight ({state.in_flight}); release deferred until completion",
                    **state.to_dict(now),
                }
            state.holder = None
            state.acquired_at = None
            state.expires_at = None
            state.owner_pid = None
            state.release_pending = False
            return {"released": True, **state.to_dict(now)}

    def status(self) -> dict:
        """Return current writer lock status."""
        with self._locked_state() as state:
            now = self._clock()
            self._reconcile_state(state, now)
            return state.to_dict(now)
