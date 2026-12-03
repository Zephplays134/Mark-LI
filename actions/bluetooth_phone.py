"""bluetooth_phone.py — MarkVII 100 meets the iPhone over Bluetooth.

One tool, four verbs:

    scan        list the paired Bluetooth devices, pointing at the iPhone
    status      say whether the iPhone's link is up right now
    connect     bring the link up
    disconnect  drop it

WHY THIS TOOL EXISTS
    The phone feature speaks with the assistant's own voice, and the Google
    Voice call plays through the computer's audio output. Put the iPhone on
    that output over Bluetooth and the voice walks computer -> Bluetooth ->
    iPhone -> caller. This tool runs that link.

WHAT AN iPHONE ALLOWS
    An iPhone does not expose a command channel over Bluetooth to a desktop
    app. What it does offer, and what this tool uses, is the audio path: the
    iPhone paired and connected as this computer's Bluetooth audio device.
    Pairing itself cannot be automated — the phone has to accept it — so the
    user pairs once in Settings > Bluetooth and the tool takes it from there.

PLATFORM HONESTY
    Linux: bluetoothctl connects and disconnects directly; the results are
    real. Windows and macOS: the operating system owns the Connect button.
    The tool reports what it can see (paired devices, best-effort state),
    opens the right settings page when asked to connect or disconnect, and
    never claims a link it did not watch happen — a `started` outcome, not
    a `done`.

Answers are facts in core.outcome's machine shape, never prose: the model
writes the sentence in the user's language.
"""

import json
import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

from core import outcome

_DEFAULT_IPHONE_NAME = "iPhone"
_SUBPROCESS_TIMEOUT_SECONDS = 25


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def _iphone_name() -> str:
    """The device to look for, from config/api_keys.json's phone section."""
    try:
        raw = json.loads(
            (_base_dir() / "config" / "api_keys.json").read_text(encoding="utf-8")
        )
        section = raw.get("phone", {}) if isinstance(raw, dict) else {}
        name = (
            str(section.get("iphone_name") or "").strip()
            if isinstance(section, dict) else ""
        )
        return name or _DEFAULT_IPHONE_NAME
    except Exception:
        return _DEFAULT_IPHONE_NAME


def _os_name() -> str:
    system = platform.system()
    if system == "Darwin":
        return "mac"
    if system == "Linux":
        return "linux"
    return "windows"


def _run_text(args: list, timeout: int = _SUBPROCESS_TIMEOUT_SECONDS) -> str:
    try:
        out = subprocess.run(
            args, capture_output=True, text=True, timeout=timeout
        )
        return (out.stdout or "") + (out.stderr or "")
    except Exception as exc:
        return f"error: {exc}"


def _match(devices: list, want: str):
    want_lower = (want or "").lower()
    for device in devices:
        if want_lower in str(device.get("name", "")).lower():
            return device
    return None


def _names(devices: list, limit: int = 10) -> str:
    return ", ".join(str(d.get("name", "")) for d in devices[:limit]) or "none found"


# ── Windows ──────────────────────────────────────────────────────────────────

def _ps_json(script: str) -> list:
    out = subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True, text=True, timeout=_SUBPROCESS_TIMEOUT_SECONDS,
    )
    text = (out.stdout or "").strip()
    if not text:
        return []
    data = json.loads(text)
    return data if isinstance(data, list) else [data]


def _win_devices() -> list:
    try:
        rows = _ps_json(
            "Get-PnpDevice -Class Bluetooth | "
            "Select-Object -Property FriendlyName, Status | "
            "ConvertTo-Json -Compress"
        )
    except Exception:
        return []
    devices = []
    for row in rows:
        name = str(row.get("FriendlyName") or "").strip()
        if not name:
            continue
        devices.append({"name": name, "status": str(row.get("Status") or "").strip()})
    return devices


def _win_open_settings(verb: str, device: str) -> str:
    try:
        os.startfile("ms-settings:bluetooth")
    except Exception:
        try:
            subprocess.run(
                ["cmd", "/c", "start", "", "ms-settings:bluetooth"], timeout=10
            )
        except Exception as exc:
            return outcome.failed(
                "bluetooth_phone",
                f"the Bluetooth settings page would not open ({exc})",
                verb=verb,
                device=device,
            )
    return outcome.started(
        "bluetooth_phone",
        verb=verb,
        device=device,
        state="the Bluetooth settings page is open — select the device and press Connect or Disconnect there",
    )


# ── macOS ────────────────────────────────────────────────────────────────────

def _mac_devices() -> list:
    try:
        out = subprocess.run(
            ["system_profiler", "SPBluetoothDataType", "-json"],
            capture_output=True, text=True, timeout=_SUBPROCESS_TIMEOUT_SECONDS,
        )
        data = json.loads(out.stdout or "{}")
    except Exception:
        return []
    devices = []

    def walk(node):
        if isinstance(node, dict):
            name = node.get("device_name") or node.get("local_name") or node.get("general_name")
            if name:
                entry = {"name": str(name if not isinstance(name, list) else name[0])}
                address = node.get("device_address") or node.get("address")
                if address:
                    entry["address"] = str(
                        address if not isinstance(address, list) else address[0]
                    )
                devices.append(entry)
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)

    walk(data)
    seen, unique = set(), []
    for device in devices:
        if device["name"] not in seen:
            seen.add(device["name"])
            unique.append(device)
    return unique


def _mac_verb(verb: str, want: str) -> str:
    devices = _mac_devices()
    hit = _match(devices, want)
    blueutil = shutil.which("blueutil")

    if verb == "scan":
        return outcome.done(
            "bluetooth_phone",
            verb="scan",
            device=str((hit or {}).get("name", "")),
            paired=_names(devices),
        )

    if verb == "status":
        if hit and blueutil:
            out = _run_text([blueutil, "--connected"])
            if hit.get("address", "") and hit["address"] in out:
                return outcome.done(
                    "bluetooth_phone", verb="status",
                    device=hit["name"], state="connected",
                )
            return outcome.done(
                "bluetooth_phone", verb="status",
                device=hit["name"], state="paired, not connected",
            )
        return outcome.done(
            "bluetooth_phone",
            verb="status",
            device=str((hit or {}).get("name", "")),
            state="macOS keeps the connection state from this tool; paired devices seen: "
                  + _names(devices),
        )

    if not blueutil:
        try:
            subprocess.run(
                ["open", "x-apple.systempreferences:com.apple.preferences.Bluetooth"],
                timeout=10,
            )
        except Exception:
            pass
        return outcome.started(
            "bluetooth_phone",
            verb=verb,
            device=str((hit or {}).get("name", want)),
            state="the Bluetooth settings pane is open — press Connect or Disconnect "
                  "there, or install blueutil for hands-free links",
        )

    address = str((hit or {}).get("address", ""))
    if not address:
        return outcome.failed(
            "bluetooth_phone",
            f"no Bluetooth device matching '{want}' is paired, so there is nothing to {verb}",
            verb=verb,
        )
    flag = "--connect" if verb == "connect" else "--disconnect"
    out = _run_text([blueutil, flag, address])
    lowered = out.lower()
    if "error" in lowered or "fail" in lowered:
        return outcome.failed(
            "bluetooth_phone",
            f"blueutil did not confirm the {verb}: {out.strip()[:200]}",
            verb=verb,
            device=hit["name"],
        )
    return outcome.done(
        "bluetooth_phone",
        verb=verb,
        device=hit["name"],
        address=address,
        state=f"{verb}ed over Bluetooth",
    )


# ── Linux ────────────────────────────────────────────────────────────────────

def _btctl(*args, timeout: int = _SUBPROCESS_TIMEOUT_SECONDS) -> str:
    try:
        out = subprocess.run(
            ["bluetoothctl", *args], capture_output=True, text=True, timeout=timeout
        )
        return out.stdout or ""
    except Exception:
        return ""


def _linux_devices() -> list:
    devices = []
    for line in _btctl("devices").splitlines():
        parts = line.strip().split(" ", 2)
        if len(parts) == 3 and parts[0] == "Device":
            devices.append({"name": parts[2], "address": parts[1]})
    return devices


def _linux_state(address: str) -> bool:
    return "Connected: yes" in _btctl("info", address)


def _linux_verb(verb: str, want: str) -> str:
    if not shutil.which("bluetoothctl"):
        return outcome.failed(
            "bluetooth_phone",
            "bluetoothctl (BlueZ) is not installed on this machine",
            verb=verb,
        )
    devices = _linux_devices()
    hit = _match(devices, want)

    if verb == "scan":
        return outcome.done(
            "bluetooth_phone",
            verb="scan",
            device=str((hit or {}).get("name", "")),
            paired=_names(devices),
        )

    if verb == "status":
        if not hit:
            return outcome.failed(
                "bluetooth_phone",
                f"no Bluetooth device matching '{want}' is paired — pair it once, then ask again",
                verb=verb,
            )
        state = "connected" if _linux_state(hit["address"]) else "not connected"
        return outcome.done(
            "bluetooth_phone",
            verb="status",
            device=hit["name"],
            address=hit["address"],
            state=state,
        )

    if not hit:
        return outcome.failed(
            "bluetooth_phone",
            f"no Bluetooth device matching '{want}' is paired, so there is nothing to {verb}",
            verb=verb,
        )

    address = hit["address"]
    if verb == "connect":
        text = _btctl("connect", address, timeout=30)
        if "Connection successful" in text:
            return outcome.done(
                "bluetooth_phone",
                verb="connect",
                device=hit["name"],
                address=address,
                state="connected over Bluetooth",
            )
        lines = [line for line in text.strip().splitlines() if line.strip()]
        detail = lines[-1] if lines else "bluetoothctl said nothing"
        return outcome.failed(
            "bluetooth_phone",
            f"the link did not come up: {detail}",
            verb=verb,
            device=hit["name"],
        )

    text = _btctl("disconnect", address, timeout=30)
    if "Successfully disconnected" in text:
        return outcome.done(
            "bluetooth_phone",
            verb="disconnect",
            device=hit["name"],
            address=address,
            state="link dropped",
        )
    return outcome.unverified(
        "bluetooth_phone",
        "bluetoothctl did not confirm the disconnect — check the device status",
        verb=verb,
        device=hit["name"],
    )


# ── The tool ─────────────────────────────────────────────────────────────────

def bluetooth_phone(parameters=None, player=None, session_memory=None) -> str:
    params = dict(parameters or {})
    verb = str(params.get("action") or params.get("verb") or "").strip().lower()
    want = str(params.get("device") or _iphone_name()).strip()
    os_name = _os_name()

    if verb not in ("scan", "status", "connect", "disconnect"):
        return outcome.ask(
            "bluetooth_phone",
            "scan the paired Bluetooth devices, check the iPhone's link, "
            "or connect or disconnect it?",
        )

    if os_name == "windows":
        devices = _win_devices()
        hit = _match(devices, want)
        if verb in ("scan", "status"):
            if verb == "scan":
                return outcome.done(
                    "bluetooth_phone",
                    verb="scan",
                    device=str((hit or {}).get("name", "")),
                    paired=_names(devices),
                    note="Windows reports device state best-effort; OK means present and working",
                )
            if not hit:
                return outcome.failed(
                    "bluetooth_phone",
                    f"no Bluetooth device matching '{want}' is paired — pair it once in "
                    "Settings > Bluetooth, then ask again",
                    verb=verb,
                )
            return outcome.done(
                "bluetooth_phone",
                verb="status",
                device=hit["name"],
                state=f"Windows reports {hit['status']} (OK means the device is present and working)",
            )
        if not hit:
            return outcome.failed(
                "bluetooth_phone",
                f"no Bluetooth device matching '{want}' is paired, so there is nothing to {verb}",
                verb=verb,
            )
        return _win_open_settings(verb, hit["name"])

    if os_name == "mac":
        return _mac_verb(verb, want)

    return _linux_verb(verb, want)


TOOL = {
    "name": "bluetooth_phone",
    "description": (
        "Connects MarkVII 100 to the user's iPhone over Bluetooth so the "
        "assistant's own voice and the Google Voice call audio play through "
        "the phone's speakers. action='scan' lists the paired Bluetooth "
        "devices and points at the iPhone, action='status' reports whether "
        "the iPhone's link is up, action='connect' and action='disconnect' "
        "move the link. The iPhone is matched by name — config "
        "'phone.iphone_name', default 'iPhone', so 'iPhone 17' matches. "
        "Pairing itself is not automatable (the phone must accept it), so if "
        "scan finds nothing, tell the user to pair once in Settings > "
        "Bluetooth. On Linux the tool connects and disconnects directly and "
        "status=done means the link really changed. On Windows and macOS the "
        "operating system owns the button: a connect or disconnect there "
        "opens the right settings page and answers with status=started — "
        "say the settings page is open and the button is the user's, never "
        "claim the link moved."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": "scan, status, connect or disconnect",
            },
            "device": {
                "type": "STRING",
                "description": "device name to match, default the configured iPhone name",
            },
        },
        "required": ["action"],
    },
    "handler": bluetooth_phone,
    "tier": "core",
}
