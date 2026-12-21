"""Read-only startup readiness checks and safe local cache warm-up.

MARK 100 addon: the six readiness checks used to run one after another, so
startup waited for the SUM of their times. They touch different subsystems
(audio devices, the app catalog, memory, ...), so they now all run at once
and the report waits only for the slowest one. Row order and wording are
unchanged, and each check still guards its own failure exactly as before.
"""
from __future__ import annotations

import threading
import time


def _row(name: str, state: str, detail: str) -> dict[str, str]:
    return {"name": name, "state": state, "detail": detail}


def _rows_ai_engine() -> list[dict[str, str]]:
    try:
        from core import gemini
        from memory.config_manager import (
            PROVIDER_MODE_GEMINI, get_pipeline, get_provider_config, get_provider_mode,
        )

        mode = get_provider_mode()
        if mode == PROVIDER_MODE_GEMINI:
            configured = bool(gemini.api_key())
            return [_row(
                "AI ENGINE",
                "READY" if configured else "NEEDS SETUP",
                "Gemini Live is configured; connection is checked when JARVIS connects."
                if configured else "No Gemini key is configured. Choose a local pipeline in ENGINE & PROVIDERS.",
            )]
        pipeline = get_pipeline()
        provider_id = str(pipeline.get("llm") or "").strip()
        if not provider_id:
            return [_row("AI ENGINE", "NEEDS SETUP", "Choose a language model in the pipeline.")]
        from providers import registry
        missing = registry.missing_fields(
            provider_id, get_provider_config(provider_id)
        )
        return [_row(
            "AI ENGINE",
            "NEEDS SETUP" if missing else "READY",
            f"{provider_id} needs: {', '.join(missing)}"
            if missing else
            f"{provider_id} is configured; connectivity is checked when JARVIS connects.",
        )]
    except Exception as exc:
        return [_row("AI ENGINE", "CHECK FAILED", f"Could not inspect provider settings ({type(exc).__name__}).")]


def _rows_audio() -> list[dict[str, str]]:
    try:
        from core import audio_devices
        from memory.config_manager import get_input_device, get_output_device

        inputs = audio_devices.list_devices("input")
        outputs = audio_devices.list_devices("output")
        selected_input = get_input_device()
        selected_output = get_output_device()
        missing_selected = (
            bool(selected_input and selected_input not in inputs)
            or bool(selected_output and selected_output not in outputs)
        )
        if not inputs and not outputs:
            state = "NO DEVICES"
        elif not inputs or not outputs:
            state = "LIMITED"
        else:
            state = "DEFAULT FALLBACK" if missing_selected else "READY"
        detail = f"{len(inputs)} microphone(s), {len(outputs)} speaker(s) detected."
        if missing_selected:
            detail += " A saved device is unavailable; audio will fall back to the system default."
        return [_row("AUDIO", state, detail)]
    except Exception as exc:
        return [_row("AUDIO", "CHECK FAILED", f"Could not enumerate audio devices ({type(exc).__name__}).")]


def _rows_os_controls() -> list[dict[str, str]]:
    try:
        from core.platform_support import detect

        support = detect()
        if not support.fully_capable:
            detail = support.notes[0] if support.notes else "Some computer-control features are unavailable."
            return [_row("OS CONTROLS", "LIMITED", detail)]
        if support.os_name == "macOS":
            return [_row(
                "OS CONTROLS", "CHECK AT USE",
                "macOS Accessibility and Screen Recording permissions are verified by the OS when needed.",
            )]
        return [_row("OS CONTROLS", "READY", f"{support.os_name} session detected.")]
    except Exception as exc:
        return [_row("OS CONTROLS", "CHECK FAILED", f"Platform check failed ({type(exc).__name__}).")]


def _rows_vision() -> list[dict[str, str]]:
    try:
        from actions import screen_processor
        from core.platform_support import detect

        support = detect()
        screen_ok = bool(screen_processor._MSS and support.can_capture_screen)
        camera_ok = bool(screen_processor._CV2)
        vision_state = "READY" if screen_ok and camera_ok else "LIMITED"
        return [_row(
            "VISION",
            vision_state,
            f"Screen capture {'ready' if screen_ok else 'unavailable'}; "
            f"camera module {'installed' if camera_ok else 'not installed'}. "
            "Device and permission checks happen when requested.",
        )]
    except Exception as exc:
        return [_row("VISION", "CHECK FAILED", f"Could not inspect vision components ({type(exc).__name__}).")]


def _rows_memory() -> list[dict[str, str]]:
    try:
        from memory.memory_manager import memory_status

        readable, entries, proposal_count = memory_status()
        if readable:
            return [_row(
                "MEMORY",
                "READY",
                f"Local store readable; {entries} saved item(s), "
                f"{proposal_count} suggestion(s) awaiting review.",
            )]
        return [_row("MEMORY", "CHECK FAILED", "Local memory store could not be read.")]
    except Exception as exc:
        return [_row("MEMORY", "CHECK FAILED", f"Local memory could not be read ({type(exc).__name__}).")]


def _rows_app_catalog() -> list[dict[str, str]]:
    try:
        from core.installed_apps import catalog

        apps = catalog()
        return [_row(
            "APP CATALOG",
            "READY" if apps else "EMPTY",
            f"{len(apps)} installed application(s) indexed for faster name-based launch."
            if apps else "No installed applications were indexed.",
        )]
    except Exception as exc:
        return [_row("APP CATALOG", "CHECK FAILED", f"Application discovery failed ({type(exc).__name__}).")]


# In report order; each entry runs in its own daemon thread.
_CHECKS = (
    ("AI ENGINE", _rows_ai_engine),
    ("AUDIO", _rows_audio),
    ("OS CONTROLS", _rows_os_controls),
    ("VISION", _rows_vision),
    ("MEMORY", _rows_memory),
    ("APP CATALOG", _rows_app_catalog),
)
_CHECK_TIMEOUT_SEC = 15.0


def collect() -> list[dict[str, str]]:
    """Return bounded, non-secret readiness details for the GUI.

    Network reachability, camera permissions and OS grants are not probed here:
    they are tested only when the user invokes those capabilities.
    All six checks run at once (MARK 100 addon); a check that has not finished
    within _CHECK_TIMEOUT_SEC reports CHECK FAILED instead of stalling startup.
    """
    results: list[list[dict[str, str]] | None] = [None] * len(_CHECKS)
    problems: list[str | None] = [None] * len(_CHECKS)

    def _run(index: int, fn) -> None:
        try:
            results[index] = fn()
        except Exception as exc:  # belt and braces: the checks guard themselves
            problems[index] = f"Could not run the check ({type(exc).__name__})."

    threads = []
    for i, (_label, fn) in enumerate(_CHECKS):
        t = threading.Thread(target=_run, args=(i, fn), daemon=True,
                             name=f"startup-check-{_label.lower().replace(' ', '-')}")
        t.start()
        threads.append(t)

    deadline = time.monotonic() + _CHECK_TIMEOUT_SEC
    for t in threads:
        t.join(timeout=max(0.0, deadline - time.monotonic()))

    rows: list[dict[str, str]] = []
    for i, (label, _fn) in enumerate(_CHECKS):
        if results[i]:
            rows.extend(results[i])
        else:
            rows.append(_row(
                label, "CHECK FAILED",
                problems[i] or f"Check did not finish within {int(_CHECK_TIMEOUT_SEC)}s.",
            ))
    return rows


def summary(rows: list[dict[str, str]]) -> tuple[str, str]:
    """Return compact overall state and counts for the HUD."""
    ready = sum(row.get("state") == "READY" for row in rows)
    limited = sum(row.get("state") not in ("READY",) for row in rows)
    state = "READY" if limited == 0 else "LIMITED"
    return state, f"{ready}/{len(rows)} systems ready; {limited} need attention or verification."
