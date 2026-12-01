"""
core/safety_mark_58.py — the Safety Mark 58 layer.

MarkVII 100 ships this on top of the confirmation gate (core/confirm.py).
The gate asks a human before one irreversible action runs; Safety Mark 58
adds the layer around it:

  1. Every call it sees is sorted into a risk tier (INFO / GUARDED / LOCKED)
     by name and by whether the caller declared it irreversible.
  2. A LOCKED call that reaches the confirmation gate gets a wider window —
     the gate's own TIMEOUT_SECONDS is raised for it, never lowered.
  3. Every verdict is appended to data/safety_audit.jsonl, one JSON line per
     call, so what was asked for and what was decided can be read back later.

The design is additive on purpose. install() wraps the gate instead of
replacing it, the audit write is best-effort (a read-only disk can never
block a real action), and if this file is missing the app behaves exactly
as it did before MarkVII 100.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

NAME = "Safety Mark 58"
MARK = "MARK VII 100"

INFO, GUARDED, LOCKED = "INFO", "GUARDED", "LOCKED"

# The wider window a LOCKED call gets at the gate, in seconds. The gate's
# own default (90 s) is tuned to "hang on, let me look at the screen"; a
# shutdown or a delete deserves a longer one.
LOCKED_TIMEOUT_SECONDS = 240.0

# Names (lowercased substrings matched against the action key) that land in
# LOCKED. Deliberately narrow: a tier that catches everything is ignored.
_LOCKED_MARKERS = (
    "shutdown", "restart", "reboot", "power", "logout", "log_off",
    "delete", "remove", "uninstall", "format", "wipe",
    "network", "wifi", "wi_fi", "airplane",
    "kill", "terminate", "revoke",
)

# State-changing without being destructive.
_GUARDED_MARKERS = (
    "settings", "config", "install", "volume", "brightness", "display",
    "move", "rename", "send", "message", "email", "file_", "write",
)

_AUDIT_PATH = Path(__file__).resolve().parent.parent / "data" / "safety_audit.jsonl"

_installed = False


@dataclass(frozen=True)
class Decision:
    """The verdict for one call. Never mutates anything by itself."""
    tier: str
    confirm_required: bool
    note: str
    timeout_seconds: float


def assess(action: str, params: Optional[dict] = None,
           irreversible: bool = False) -> Decision:
    """Tier one call. Pure: reads nothing, writes nothing, decides only."""
    name = (action or "").lower()
    if any(m in name for m in _LOCKED_MARKERS):
        tier = LOCKED
    elif irreversible or any(m in name for m in _GUARDED_MARKERS):
        tier = GUARDED
    else:
        tier = INFO

    if tier == LOCKED:
        return Decision(tier, True,
                        "locked by Safety Mark 58: needs a human at the gate",
                        LOCKED_TIMEOUT_SECONDS)
    if tier == GUARDED:
        return Decision(tier, irreversible,
                        "guarded: logged, undo stays available",
                        0.0)
    return Decision(INFO, False, "info: read-only work", 0.0)


def audit(event: str, subject: str, decision: Decision,
          outcome: str = "pending") -> None:
    """Append one JSON line to the audit log. Best-effort by design."""
    try:
        _AUDIT_PATH.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "mark": MARK,
            "event": event,
            "subject": subject,
            "tier": decision.tier,
            "note": decision.note,
            "outcome": outcome,
        }
        with _AUDIT_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        # A full disk, a read-only volume: the action must still run.
        pass


def install(confirm_gate: Any, log: Optional[Callable[[str], None]] = None) -> None:
    """Wire the layer onto the confirmation gate. Called once from main.py.

    Wraps confirm.request so every irreversible ask is tiered and logged
    before it is parked, and raises the gate's window for LOCKED calls.
    The original gate behaviour is preserved exactly otherwise.
    """
    global _installed
    if _installed:
        return
    _installed = True

    original_request = confirm_gate.request

    def guarded_request(key: str, title: str, detail: str,
                        run: Callable[[], str]) -> str:
        decision = assess(key, {"title": title}, irreversible=True)
        audit("confirm.request", title, decision)
        if decision.tier == LOCKED and decision.timeout_seconds > confirm_gate.TIMEOUT_SECONDS:
            confirm_gate.TIMEOUT_SECONDS = decision.timeout_seconds
        if log:
            log(f"SYS: {NAME} — {decision.tier} · {title}")
        return original_request(key, title, detail, run)

    confirm_gate.request = guarded_request
    audit("install", NAME, assess(NAME))
    if log:
        log(f"SYS: {NAME} active — every risky call is tiered, gated and logged")
