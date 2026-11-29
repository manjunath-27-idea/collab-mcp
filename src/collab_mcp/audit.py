"""Structured cross-agent audit logger (activity.jsonl + activity.log)."""

from __future__ import annotations

import json
import threading
from collections import deque
from datetime import datetime, timezone
from pathlib import Path


class AuditLogger:
    """Appends and queries cross-client tool activity."""

    def __init__(self, log_dir: Path) -> None:
        self.log_dir = log_dir
        self.jsonl_path = log_dir / "activity.jsonl"
        self.text_path = log_dir / "activity.log"
        self._lock = threading.Lock()

    def record(self, client: str, tool: str, status: str, detail: str = "") -> dict:
        """Write a structured audit record to both JSONL and human-readable log."""
        ts = datetime.now(timezone.utc).isoformat()
        entry = {
            "ts": ts,
            "client": client.strip().lower(),
            "tool": tool,
            "status": status,
            "detail": detail,
        }
        line_text = f"[{ts}] [{entry['client']}] {tool} -> {status}"
        if detail:
            line_text += f" | {detail}"

        with self._lock:
            self.log_dir.mkdir(parents=True, exist_ok=True)
            with self.jsonl_path.open("a", encoding="utf-8") as fj:
                fj.write(json.dumps(entry, ensure_ascii=False) + "\n")
            with self.text_path.open("a", encoding="utf-8") as ft:
                ft.write(line_text + "\n")
        return entry

    def tail(self, limit: int = 30, client: str | None = None) -> list[dict]:
        """Return up to `limit` valid recent audit entries, skipping any corrupt/half-written lines."""
        if limit <= 0:
            raise ValueError("limit must be positive")
        filter_client = client.strip().lower() if client else None

        with self._lock:
            if not self.jsonl_path.exists():
                return []
            recent: deque[dict] = deque(maxlen=limit)
            with self.jsonl_path.open("r", encoding="utf-8", errors="replace") as fh:
                for raw in fh:
                    stripped = raw.strip()
                    if not stripped:
                        continue
                    try:
                        item = json.loads(stripped)
                    except json.JSONDecodeError:
                        continue
                    if not isinstance(item, dict):
                        continue
                    if filter_client and item.get("client") != filter_client:
                        continue
                    recent.append(item)
            return list(recent)
