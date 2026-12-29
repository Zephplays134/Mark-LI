"""
plugins/fo_bridge.py — the MARK 100 addon's bridge to Fo, the user's
outside assistant (wajo.ai).

"Ask Fo to find me a flight to Lisbon" hands the request to Fo the way the
user's own mail would: the bridge fills in a draft to Fo's address and opens
it in the default mail program. Nothing sends by itself — the mail is the
user's to send, one click — and Fo's reply lands in the inbox they send it
from, which is exactly where Fo answers mail.

The address is Fo's own inbox, never a support queue. Override it under
"mark100" → "fo_email" in config/api_keys.json if the user's Fo address
changes.
"""
from __future__ import annotations

import json
import webbrowser
from pathlib import Path
from urllib.parse import urlencode

FO_EMAIL_DEFAULT = "pdiger12093@fo.wajo.ai"

_CONFIG_NAME = Path("config") / "api_keys.json"


def _mark100_settings() -> dict:
    """Optional overrides from config/api_keys.json → "mark100": {...}."""
    try:
        data = json.loads(_CONFIG_NAME.read_text(encoding="utf-8"))
        section = data.get("mark100")
        return section if isinstance(section, dict) else {}
    except Exception:
        return {}


def _fo_email() -> str:
    raw = str(_mark100_settings().get("fo_email") or "").strip()
    if "@" in raw:
        return raw
    return FO_EMAIL_DEFAULT


def _mailto_url(to: str, subject: str, body: str) -> str:
    return "mailto:{}?{}".format(to, urlencode({"subject": subject, "body": body}))


def run(parameters: dict, player=None, session_memory=None) -> str:
    params = parameters or {}
    message = str(params.get("message") or "").strip()
    if not message:
        return ("Tell me what to hand to Fo — 'ask Fo to book me a table "
                "Friday' — and I will open the draft.")
    subject = str(params.get("subject") or "").strip() or "A request from JARVIS"

    url = _mailto_url(_fo_email(), subject, message)
    opened = False
    try:
        opened = webbrowser.open(url)
    except Exception:
        opened = False

    if not opened:
        return ("I could not open your mail program. The draft is ready to "
                f"paste: to {_fo_email()}, subject '{subject}', message: "
                f"{message}")
    if player is not None:
        try:
            player.write_log(f"JARVIS: Draft to Fo opened — {subject}")
        except Exception:
            pass
    return ("The draft to Fo is open in your mail program. Send it from "
            "there and the reply lands in your inbox.")


PLUGIN = {
    "name": "fo_bridge",
    "description": (
        "Hand a request to Fo, the user's Wajo assistant, by opening a "
        "pre-filled email draft. Trigger on 'ask Fo to ...', 'have Fo look "
        "into ...', 'send this to my other assistant'. Do NOT use it for "
        "things JARVIS can do itself (searches, timers, system status) — "
        "this is for work the user wants Fo to pick up. The draft opens in "
        "the user's mail program; it never sends on its own."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "message": {"type": "STRING",
                        "description": "The request, written so Fo can act on it"},
            "subject": {"type": "STRING",
                        "description": "Email subject. Optional."},
        },
        "required": ["message"],
    },
}
