"""phone_calls.py — MarkVII 100 reaches the telephone network.

One tool, three verbs:

    call    put a call on the line — or open it ready to dial
    text    send a text message to a number
    status  ask the provider where a placed call stands (Twilio mode)

The line the assistant calls and texts FROM is its own: (607) 319-2493
(+16073192493), kept in config/api_keys.json under the "phone" section.

TWO PROVIDERS, ONE TOOL

    google_voice (default)   no API keys, nothing to install: the tool drives
                             voice.google.com in the user's default browser,
                             signed in to the Google account that owns the
                             line. Google Voice has no public API, so the tool
                             is honest about what it did: a call OPENS the
                             dialer with the number loaded and the Call
                             button stays human; once it connects, the
                             message is spoken in the assistant's own voice
                             through the speakers, and the call's microphone
                             carries it to the caller. A text is typed into
                             that number's thread and Enter is pressed,
                             reported as unverified because nothing
                             machine-readable can confirm delivery.

    twilio                   the fully hands-free way, when the user adds an
                             Account SID and Auth Token: calls carry a spoken
                             message read to whoever answers, and status
                             checks work against the REST API.

A call is irreversible the moment it rings, so the tool holds its own gate
in front of both providers: the first call verb returns a question naming
the number, and the call is placed or opened only when the assistant comes
back with confirm=true after the user said yes.

Answers are facts in core.outcome's machine shape, never prose: the model
writes the sentence in the user's language.
"""

import base64
import json
import re
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from pathlib import Path

from core import outcome
from core.lazyimport import LazyModule, installed

_DEFAULT_NUMBER = "+16073192493"  # (607) 319-2493 — MarkVII 100's own line
_PROVIDER_TIMEOUT_SECONDS = 15
_PAGE_SETTLE_SECONDS = 1.2

_PYAUTOGUI = installed("pyautogui")
_PYPERCLIP = installed("pyperclip")
pyautogui = LazyModule("pyautogui")
pyperclip = LazyModule("pyperclip")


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
    return {
        "provider": str(section.get("provider") or "google_voice").strip().lower(),
        "account_sid": str(section.get("account_sid") or "").strip(),
        "auth_token": str(section.get("auth_token") or "").strip(),
        "number": _to_e164(section.get("number")) or _DEFAULT_NUMBER,
        "voice_delay_seconds": _as_float(section.get("voice_delay_seconds"), 12.0),
        "voice_repeats": int(_as_float(section.get("voice_repeats"), 3.0)),
    }


def _as_float(raw, default: float) -> float:
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


def _os_name() -> str:
    if sys.platform == "darwin":
        return "mac"
    if sys.platform.startswith("linux"):
        return "linux"
    return "windows"


def _paste_and_send(text: str) -> None:
    """Paste into the focused field and press Enter — the same trust level
    send_message already operates at."""
    pyperclip.copy(text)
    time.sleep(0.15)
    hotkey = ("command", "v") if _os_name() == "mac" else ("ctrl", "v")
    pyautogui.hotkey(*hotkey)
    time.sleep(0.3)
    pyautogui.press("enter")


# ── The assistant's own voice ────────────────────────────────────────────────

def _speak_the_message(message: str, speak, cfg: dict) -> None:
    """Speak the message in the assistant's own voice, on a timer, so the
    call has time to connect first. Daemon thread: the tool returns at once.
    The Google Voice web call uses the computer's microphone, so the caller
    hears the speakers through it — like a phone held up to a speaker."""
    delay = max(2.0, cfg["voice_delay_seconds"])
    repeats = max(1, cfg["voice_repeats"])

    def run():
        try:
            time.sleep(delay)
            for _ in range(repeats):
                speak(message)
                time.sleep(8.0)
        except Exception:
            pass

    threading.Thread(
        target=run, daemon=True, name="phone_calls-own-voice"
    ).start()


# ── Google Voice: the keyless default ────────────────────────────────────────

def _gv_call(to: str, cfg: dict, message: str, speak) -> str:
    """Google's documented deep link opens the dialer with the number loaded.
    The Call button is never pressed by the tool: Google Voice has no API,
    so nothing here may claim a dial it cannot see."""
    url = "https://voice.google.com/u/0/calls?a=nc," + urllib.parse.quote(to, safe="")
    if not webbrowser.open(url):
        return outcome.failed(
            "phone_calls",
            "no default browser would open, so the Google Voice dialer never appeared",
            to=_pretty(to),
        )
    if speak and message:
        _speak_the_message(message, speak, cfg)
        voice = (
            "message spoken in the assistant's own voice starting about "
            f"{int(cfg['voice_delay_seconds'])}s after open, "
            f"{cfg['voice_repeats']} times, 8s apart"
        )
    else:
        voice = "no message given or no voice channel, so nothing was spoken"
    return outcome.done(
        "phone_calls",
        verb="call",
        provider="google_voice",
        to=_pretty(to),
        line=_pretty(cfg["number"]),
        state="dialer open with the number loaded; the Call button is the user's",
        voice=voice,
    )


def _gv_text(to: str, message: str, cfg: dict) -> str:
    """Open that number's thread (the itemId deep link only lands when a
    thread already exists) and type the message into the focused composer."""
    url = (
        "https://voice.google.com/u/0/messages?itemId=t."
        + urllib.parse.quote(to, safe="")
    )
    if not webbrowser.open(url):
        return outcome.failed(
            "phone_calls",
            "no default browser would open, so the Google Voice texts page never appeared",
            to=_pretty(to),
        )
    if not (_PYAUTOGUI and _PYPERCLIP):
        return outcome.unverified(
            "phone_calls",
            "the thread link opened but this machine lacks pyautogui or pyperclip, so nothing was typed",
            verb="text",
            to=_pretty(to),
        )
    try:
        time.sleep(_PAGE_SETTLE_SECONDS)
        _paste_and_send(message)
    except Exception as exc:
        return outcome.failed(
            "phone_calls",
            f"the message could not be typed into the Google Voice thread ({exc})",
            verb="text",
            to=_pretty(to),
        )
    return outcome.unverified(
        "phone_calls",
        "the message was pasted into that number's Google Voice thread and Enter was pressed; "
        "Google Voice has no API, so delivery is not machine-confirmed, and if the number had "
        "no thread yet nothing went out",
        verb="text",
        to=_pretty(to),
    )


# ── Twilio: the hands-free option ────────────────────────────────────────────

def _twilio_request(path: str, form: dict, cfg: dict, timeout: int) -> dict:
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


def _twilio_verb(verb: str, params: dict, cfg: dict) -> str:
    if verb == "status":
        call_sid = str(params.get("call_sid") or "").strip()
        if not call_sid:
            return outcome.ask(
                "phone_calls",
                "which call — the reference from when it was placed?",
            )
        body = _twilio_request(f"Calls/{call_sid}.json", None, cfg, _PROVIDER_TIMEOUT_SECONDS)
        if "_http_error" in body:
            return _refused(body, verb, cfg, "")
        return outcome.done(
            "phone_calls",
            verb="status",
            provider="twilio",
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
        body = _twilio_request(
            "Calls.json",
            {"To": to, "From": cfg["number"], "Twiml": twiml},
            cfg,
            _PROVIDER_TIMEOUT_SECONDS,
        )
    else:  # text
        if not message:
            return outcome.ask("phone_calls", "what should the text say?")
        body = _twilio_request(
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
            provider="twilio",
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


# ── The tool ─────────────────────────────────────────────────────────────────

def phone_calls(parameters=None, player=None, speak=None, session_memory=None) -> str:
    params = dict(parameters or {})
    verb = str(params.get("action") or params.get("verb") or "").strip().lower()
    cfg = _read_phone_config()

    if verb not in ("call", "text", "status"):
        return outcome.ask(
            "phone_calls",
            "should I call someone, text someone, or check on a call I placed?",
        )

    if cfg["provider"] == "twilio":
        if not cfg["account_sid"] or not cfg["auth_token"]:
            return outcome.failed(
                "phone_calls",
                "twilio mode is set but the credentials are missing: put the "
                "Account SID and Auth Token in the phone section of "
                "config/api_keys.json, or set provider back to google_voice",
                line=_pretty(cfg["number"]),
            )
        return _twilio_verb(verb, params, cfg)

    # google_voice — the default: no keys, the user's own signed-in browser.
    if verb == "status":
        return outcome.failed(
            "phone_calls",
            "Google Voice has no status API — check the call on voice.google.com "
            "or in the Google Voice app",
            line=_pretty(cfg["number"]),
        )

    to = _to_e164(params.get("to"))
    if not to:
        return outcome.ask("phone_calls", "which number?")

    message = str(params.get("message") or "").strip()

    if verb == "call":
        if not params.get("confirm"):
            return outcome.ask(
                "phone_calls",
                f"open the Google Voice dialer for {_pretty(to)} and speak: {message}? "
                "Say yes and it is on your screen.",
                to=_pretty(to),
                needs="confirm=true after the user says yes",
            )
        return _gv_call(to, cfg, message, speak)

    if not message:
        return outcome.ask("phone_calls", "what should the text say?")
    return _gv_text(to, message, cfg)


TOOL = {
    "name": "phone_calls",
    "description": (
        "Places calls and sends text messages from MarkVII 100's own line, "
        "(607) 319-2493. The provider is set in config/api_keys.json: "
        "'google_voice' (default, no API keys — drives voice.google.com in "
        "the default browser signed in to the user's Google account) or "
        "'twilio' (REST API, needs the Account SID and Auth Token in the "
        "phone section). action='call' dials 'to'. In google_voice mode the "
        "call OPENS the Google Voice dialer with the number already loaded "
        "and the Call button stays with the user: status=done means the "
        "dialer is open on screen — never say the call is ringing or "
        "connected. The 'message' is then spoken aloud in the ASSISTANT'S "
        "OWN voice through the speakers, timed to start after the call has "
        "had a moment to connect, and the caller hears it through the "
        "microphone — say the message will be spoken, never that it was heard. A "
        "call is irreversible, so the FIRST call attempt must have confirm "
        "unset or false: the tool answers with a question naming the number, "
        "you confirm with the user, and only after their yes do you repeat "
        "the call with confirm=true. Never dial without that yes. "
        "action='text' sends 'message' as an SMS exactly as the user asked, "
        "in the user's language; in google_voice mode it is typed into that "
        "number's thread and Enter pressed, so the answer may come back "
        "unverified — say exactly that rather than claiming delivery. "
        "action='status' with call_sid works in twilio mode only; in "
        "google_voice mode the tool reports there is no status API. If the "
        "tool says something is not set up, tell the user exactly what to "
        "add."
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
                "description": "what the call says aloud (twilio mode), or the text message body",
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
