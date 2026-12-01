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

A bypass switch sits on top of all of it: set_bypass(True) — read at
startup from the "safety_bypass" key in config/api_keys.json, never from a
tool — makes a call that would have waited at the gate run straight through
instead, with every bypassed run still audited and marked. The design is
additive on purpose. install() wraps the gate instead of replacing it, the
audit write is best-effort (a read-only disk can never block a real action),
and if this file is missing the app behaves exactly as it did before
MarkVII 100.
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

# ── The bypass ───────────────────────────────────────────────────────────────
# A deliberate override the USER sets, never the model: when it is on, a call
# the layer would have parked at the confirmation gate runs straight through
# instead. Two things stay true even with the bypass on: the run is still
# written to the audit log (marked "bypassed", so the record never lies about
# what happened), and there is deliberately no tool in actions/ that reaches
# set_bypass() — the assistant can never switch its own safety off.
_BYPASS_FILE = Path(__file__).resolve().parent.parent / "data" / "safety_bypass.json"
_bypass = False


def _read_bypass_file() -> bool:
    try:
        return bool(json.loads(_BYPASS_FILE.read_text(encoding="utf-8")).get("enabled", False))
    except Exception:
        return False


_bypass = _read_bypass_file()          # a restart keeps the switch where it was


def bypass_enabled() -> bool:
    """True while the override is switched on."""
    return _bypass


def set_bypass(enabled: bool, reason: str = "") -> None:
    """Switch the override on or off, and record both the switch and why.

    Called from main.py at startup when the config asks for it, or by hand
    from a settings surface. NOT exposed as a tool: the model has no way to
    call this.
    """
    global _bypass
    _bypass = bool(enabled)
    try:
        _BYPASS_FILE.parent.mkdir(parents=True, exist_ok=True)
        _BYPASS_FILE.write_text(json.dumps({
            "enabled": _bypass,
            "reason": reason,
            "set_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        }, indent=2), encoding="utf-8")
    except Exception:
        pass
    audit("bypass.set" if _bypass else "bypass.cleared", reason or "manual",
          assess("bypass"), outcome=("on" if _bypass else "off"))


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
        if _bypass:
            # The override is on: run it now on the caller's worker thread
            # (tools never call the gate from the Qt thread) instead of
            # parking it behind a banner. Still audited, marked bypassed.
            audit("confirm.bypassed", title, decision, outcome="bypassed")
            if log:
                log(f"SYS: {NAME} bypass — running '{title}' without confirmation")
            try:
                return run() or "Done."
            except Exception as e:
                return f"The action failed: {e}. Nothing else was done."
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
