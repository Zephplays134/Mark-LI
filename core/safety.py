"""Thread-safe safety state for the JARVIS interface.

This module has no Qt dependency.  It gives workers, plugins and the GUI one
small place to publish privacy and safety events.
"""
from __future__ import annotations

from collections import deque
from threading import Lock
import time

HISTORY_SECONDS = 60 * 60
MAX_EVENTS = 500
_lock = Lock()
_events = deque(maxlen=MAX_EVENTS)
_privacy = {"microphone": "OFF", "camera": "OFF", "screen": "OFF", "lock": "UNLOCKED"}


def _prune_events(now: float) -> None:
    cutoff = now - HISTORY_SECONDS
    while _events and _events[-1]["time"] <= cutoff:
        _events.pop()


def record(category: str, message: str, level: str = "INFO",
           details: dict | None = None) -> None:
    category = str(category or "system").strip().upper()[:24] or "SYSTEM"
    level = str(level or "INFO").strip().upper()[:8] or "INFO"
    clean_details = {}
    if isinstance(details, dict):
        for key, value in list(details.items())[:12]:
            if isinstance(value, (str, int, float, bool)):
                clean_details[str(key)[:40]] = str(value)[:160]
    entry = {
        "time": time.time(),
        "category": category,
        "level": level,
        "message": str(message or "").strip()[:500],
        "details": clean_details,
    }
    with _lock:
        _prune_events(entry["time"])
        _events.appendleft(entry)


def set_privacy(name: str, state: str) -> None:
    name = str(name or "").strip().lower()
    if name not in _privacy:
        return
    state = str(state or "OFF").strip().upper()[:16]
    with _lock:
        previous = _privacy[name]
        if previous == state:
            return
        _privacy[name] = state
    record("PRIVACY", f"{name.title()} changed: {previous} -> {state}",
           "WARN" if state in ("LIVE", "CAPTURING", "LOCKED") else "INFO",
           {"resource": name, "previous": previous, "state": state})


def snapshot_privacy() -> dict:
    with _lock:
        return dict(_privacy)


def snapshot_events(limit: int = 100) -> list[dict]:
    limit = max(1, min(200, int(limit)))
    with _lock:
        _prune_events(time.time())
        return [dict(item) for item in list(_events)[:limit]]


def event_summary() -> dict:
    with _lock:
        _prune_events(time.time())
        events = list(_events)
    return {
        "count": len(events),
        "warnings": sum(item["level"] in ("WARN", "ERROR") for item in events),
        "oldest": events[-1]["time"] if events else None,
        "expires_in": max(
            0, int(HISTORY_SECONDS - (time.time() - events[-1]["time"]))
        ) if events else HISTORY_SECONDS,
    }

