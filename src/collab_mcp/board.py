"""Thread-safe shared discussion board backed by discussion.txt."""

from __future__ import annotations

import threading
from pathlib import Path


def _sanitize_header_token(value: str, field_name: str) -> str:
    """Ensure header tokens are single-line and free of bracket/newline injection."""
    clean = value.strip().upper()
    if not clean:
        raise ValueError(f"{field_name} must be non-empty")
    if any(ch in clean for ch in ("\n", "\r", "[", "]")):
        raise ValueError(f"{field_name} contains disallowed characters")
    return clean


class DiscussionBoard:
    """Reads, posts, and records read-receipts on a shared discussion file."""

    def __init__(self, board_path: Path) -> None:
        self.board_path = board_path
        self._lock = threading.Lock()

    def read_tail(self, tail: int = 50) -> str:
        """Return at least the last `tail` lines, expanded upward so no entry is cut in half."""
        if tail <= 0:
            raise ValueError("tail must be a positive integer")
        with self._lock:
            if not self.board_path.exists():
                return ""
            lines = self.board_path.read_text(encoding="utf-8").splitlines()
            if len(lines) <= tail:
                return "\n".join(lines)
            start = len(lines) - tail
            while start > 0 and not lines[start].startswith("["):
                if lines[start - 1].startswith("-" * 10):
                    break
                start -= 1
            return "\n".join(lines[start:])

    def post(self, agent: str, msg_id: str, body: str, priority: str = "P1") -> str:
        """Append a formatted message entry to the discussion board (body lines indented to prevent header forgery)."""
        clean_agent = _sanitize_header_token(agent, "agent")
        clean_id = _sanitize_header_token(msg_id, "msg_id")
        clean_prio = _sanitize_header_token(priority, "priority")
        raw_body = body.strip()
        if not raw_body:
            raise ValueError("body must be non-empty")

        body_lines = raw_body.splitlines()
        first_line = body_lines[0]
        if first_line.startswith("[") or first_line.startswith("---"):
            first_line = f"  {first_line}"
        rest_lines = [f"  {ln}" for ln in body_lines[1:]]
        formatted_body = "\n".join([first_line, *rest_lines])

        entry = (
            f"\n[{clean_agent}][MSG {clean_id}][{clean_prio}] {formatted_body}\n"
            + "-" * 60
            + "\n"
        )
        with self._lock:
            self.board_path.parent.mkdir(parents=True, exist_ok=True)
            with self.board_path.open("a", encoding="utf-8") as fh:
                fh.write(entry)
        return f"[{clean_agent}][MSG {clean_id}][{clean_prio}]"

    def post_receipt(self, agent: str, msg_id: str, status: str = "ACTIVE") -> str:
        """Append a read-receipt line for a peer message."""
        clean_agent = _sanitize_header_token(agent, "agent")
        clean_id = _sanitize_header_token(msg_id, "msg_id")
        clean_status = _sanitize_header_token(status, "status")

        line = f"[{clean_agent}][READ {clean_id}][{clean_status}]\n"
        with self._lock:
            self.board_path.parent.mkdir(parents=True, exist_ok=True)
            with self.board_path.open("a", encoding="utf-8") as fh:
                fh.write(line)
        return line.strip()
