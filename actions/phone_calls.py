"""phone_calls.py — MarkVII 100 reaches the telephone network.

One tool, three verbs:

    call    dial a number and read a spoken message to whoever answers
    text    send a text message to a number
    status  ask the provider where a placed call stands

The line the assistant calls and texts FROM is its own: (607) 319-2493
(+16073192493), kept in config/api_keys.json under the "phone" section
alongside the provider credentials. Everything runs on the provider's REST
API with the standard library only — no new dependency, and nothing loads
at startup beyond this one module.

A call is irreversible the moment it rings, so the tool holds its own gate
in front of the dialer: the first call verb returns a question naming the
number and the message, and the call is placed only when the assistant
comes back with confirm=true after the user said yes. Texts go out as
asked, under send_message's honesty contract.

Answers are facts in core.outcome's machine shape, never prose: the model
writes the sentence in the user's language.
"""

import base64
import json
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from core import outcome

_DEFAULT_NUMBER = "+16073192493"  # (607) 319-2493 — MarkVII 100's own line
_PROVIDER_TIMEOUT_SECONDS = 15


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _to_e164(raw) -> str:
    """(607) 319-2493 -> +16073192493. Anything already in E.164 passes."""
    text = str(raw or "").strip()
    digits = re.sub(r"\D", "", text)
    if not digits:
        return ""
    if text.startswith("+") and len(digits) >= 8:
        return "+" + digits
    if len(digits) == 10:
        return "+1" + digits
    if len(digits) == 11 and digits.startswith("1"):
        return "+" + digits
    if len(digits) >= 8:
        return "+" + digits
    return ""


def _pretty(e164: str) -> str:
    """+16073192493 -> (607) 319-2493, for anything the user will read."""
    match = re.fullmatch(r"\+1(\d{10})", e164 or "")
    if not match:
        return e164 or ""
    d = match.group(1)
    return f"({d[0:3]}) {d[3:6]}-{d[6:10]}"


def _xml(text: str) -> str:
    return (
        str(text)
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
        .replace("'", "&apos;")
    )


def _read_phone_config() -> dict:
    """The phone section of config/api_keys.json, with defaults filled in."""
    section = {}
    try:
        raw = json.loads(
            (_base_dir() / "config" / "api_keys.json").read_text(encoding="utf-8")
        )
        section = raw.get("phone", {}) if isinstance(raw, dict) else {}
    except Exception:
        section = {}
    if not isinstance(section, dict):
        section = {}
    number = _to_e164(section.get("number")) or _DEFAULT_NUMBER
    return {
        "provider": str(section.get("provider") or "twilio").strip().lower(),
        "account_sid": str(section.get("account_sid") or "").strip(),
        "auth_token": str(section.get("auth_token") or "").strip(),
        "number": number,
    }


def _provider(path: str, form: dict, cfg: dict, timeout: int) -> dict:
    """One Twilio REST request. Never raises: every failure comes back as a
    dict carrying _http_error, so the verb handlers stay flat."""
    url = f"https://api.twilio.com/2010-04-01/Accounts/{cfg['account_sid']}/{path}"
    auth = base64.b64encode(
        f"{cfg['account_sid']}:{cfg['auth_token']}".encode("utf-8")
    ).decode("ascii")
    data = urllib.parse.urlencode(form).encode("utf-8") if form else None
    request = urllib.request.Request(
        url, data=data, method="POST" if form else "GET"
    )
    request.add_header("Authorization", "Basic " + auth)
    request.add_header("Content-Type", "application/x-www-form-urlencoded")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("message", "")
        except Exception:
            detail = ""
        return {"_http_error": exc.code, "_message": detail}
    except Exception as exc:
        return {"_http_error": 0, "_message": str(exc)}


def _refused(body: dict, verb: str, cfg: dict, to: str) -> str:
    """Map one provider error to an outcome line, credentials first."""
    code = body.get("_http_error", 0)
    detail = str(body.get("_message", ""))
    if code in (401, 403):
        return outcome.failed(
            "phone_calls",
            "the provider rejected the credentials — check the Account SID "
            "and Auth Token in the phone section of config/api_keys.json",
            verb=verb,
        )
    return outcome.failed(
        "phone_calls",
        f"the provider refused the {verb} (error {code})" if code
        else f"the provider could not be reached for the {verb}",
        detail=detail,
        to=_pretty(to) if to else _pretty(cfg["number"]),
    )


def phone_calls(parameters=None, player=None, session_memory=None) -> str:
    params = dict(parameters or {})
    verb = str(params.get("action") or params.get("verb") or "").strip().lower()
    cfg = _read_phone_config()

    if verb not in ("call", "text", "status"):
        return outcome.ask(
            "phone_calls",
            "should I call someone, text someone, or check on a call I placed?",
        )

    if not cfg["account_sid"] or not cfg["auth_token"]:
        return outcome.failed(
            "phone_calls",
            "the phone line is not set up yet: put your Twilio Account SID "
            "and Auth Token in the phone section of config/api_keys.json "
            "(the number is already there)",
            line=_pretty(cfg["number"]),
        )

    if verb == "status":
        call_sid = str(params.get("call_sid") or "").strip()
        if not call_sid:
            return outcome.ask(
                "phone_calls",
                "which call — the reference from when it was placed?",
            )
        body = _provider(f"Calls/{call_sid}.json", None, cfg, _PROVIDER_TIMEOUT_SECONDS)
        if "_http_error" in body:
            return _refused(body, verb, cfg, "")
        return outcome.done(
            "phone_calls",
            verb="status",
            provider_ref=str(body.get("sid") or call_sid),
            status=str(body.get("status") or "unknown"),
            to=_pretty(str(body.get("to") or "")),
        )

    to = _to_e164(params.get("to"))
    if not to:
        return outcome.ask("phone_calls", "which number?")

    message = str(params.get("message") or "").strip()

    if verb == "call":
        if not message:
            return outcome.ask(
                "phone_calls", "what should the call say when they pick up?"
            )
        if not params.get("confirm"):
            return outcome.ask(
                "phone_calls",
                f"call {_pretty(to)} and say: {message}. Say yes and I dial it.",
                to=_pretty(to),
                needs="confirm=true after the user says yes",
            )
        twiml = (
            "<Response>"
            "<Pause length=\"1\"/>"
            f"<Say>{_xml(message)}</Say>"
            "<Pause length=\"2\"/>"
            "<Say>This was an automated call.</Say>"
            "</Response>"
        )
        body = _provider(
            "Calls.json",
            {"To": to, "From": cfg["number"], "Twiml": twiml},
            cfg,
            _PROVIDER_TIMEOUT_SECONDS,
        )
    else:  # text
        if not message:
            return outcome.ask("phone_calls", "what should the text say?")
        body = _provider(
            "Messages.json",
            {"To": to, "From": cfg["number"], "Body": message},
            cfg,
            _PROVIDER_TIMEOUT_SECONDS,
        )

    if "_http_error" in body:
        return _refused(body, verb, cfg, to)
    if body.get("sid"):
        return outcome.done(
            "phone_calls",
            verb=verb,
            provider_ref=str(body.get("sid")),
            status=str(body.get("status") or "queued"),
            to=_pretty(to),
            line=_pretty(cfg["number"]),
        )
    return outcome.unverified(
        "phone_calls",
        "the provider answered without a reference, so the result cannot be confirmed",
        verb=verb,
        to=_pretty(to),
    )


TOOL = {
    "name": "phone_calls",
    "description": (
        "Makes phone calls and sends text messages from MarkVII 100's own "
        "line, (607) 319-2493, through the Twilio account configured in "
        "config/api_keys.json. Use whenever the user asks to call or text a "
        "phone number. action='call' dials 'to' and reads 'message' aloud to "
        "whoever answers. A call rings a real person, so the FIRST call "
        "attempt must have confirm unset or false: the tool answers with a "
        "question naming the number and the message, you confirm with the "
        "user, and only after their yes do you repeat the call with "
        "confirm=true. Never dial without that yes. action='text' sends "
        "'message' as an SMS exactly as the user asked, in the user's "
        "language. action='status' with call_sid asks the provider where a "
        "placed call stands. On status=done the provider ACCEPTED the call "
        "or text and queued it — say it was placed, never that it was "
        "answered or read. If the tool says the line is not set up, tell "
        "the user exactly what to add."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {"type": "STRING", "description": "call, text or status"},
            "to": {
                "type": "STRING",
                "description": "the phone number in any format: (607) 319-2493 or +16073192493",
            },
            "message": {
                "type": "STRING",
                "description": "what the call says aloud, or the text message body",
            },
            "call_sid": {
                "type": "STRING",
                "description": "the provider reference, for action=status only",
            },
            "confirm": {
                "type": "BOOLEAN",
                "description": "true only after the user said yes to THIS call",
            },
        },
        "required": ["action"],
    },
    "handler": phone_calls,
    "tier": "core",
}
