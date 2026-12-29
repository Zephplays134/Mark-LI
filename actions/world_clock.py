"""
actions/world_clock.py — the MARK 100 addon's on-device world clock.

"What time is it in Tokyo", "time difference between london and tokyo" and
"9am new york to london" are computed here, on-device, in microseconds: no
model, no network, and no guessed hours. core/prompt.txt's [TIMEZONE] block
routes every time-zone request to this tool instead of in-head answers.

ZONE DATA AND THE HONEST FALLBACK
    Every city carries both its IANA zone name and its standard UTC offset.
    Wherever a zone database exists (Linux, macOS, and Windows with the
    `tzdata` package), the IANA name gives the exact, DST-aware answer. On a
    system without one the tool falls back to the standard offset and says
    "standard time" in the answer, rather than inventing a DST shift it
    cannot check.
"""
from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

try:
    from zoneinfo import ZoneInfo
except Exception:  # pragma: no cover — Python < 3.9
    ZoneInfo = None

_HELP = ("Tell me a city ('time in tokyo'), two cities ('time difference "
         "between london and tokyo'), or a time and two cities "
         "('9am new york to london').")

# City key → (IANA zone, standard UTC offset in hours).
_CITIES: dict[str, tuple[str, float]] = {
    "new york":        ("America/New_York", -5), "los angeles": ("America/Los_Angeles", -8),
    "san francisco":   ("America/Los_Angeles", -8), "seattle": ("America/Los_Angeles", -8),
    "chicago":         ("America/Chicago", -6), "denver": ("America/Denver", -7),
    "phoenix":         ("America/Phoenix", -7), "houston": ("America/Chicago", -6),
    "dallas":          ("America/Chicago", -6), "boston": ("America/New_York", -5),
    "washington dc":   ("America/New_York", -5), "atlanta": ("America/New_York", -5),
    "miami":           ("America/New_York", -5), "toronto": ("America/Toronto", -5),
    "vancouver":       ("America/Vancouver", -8), "honolulu": ("Pacific/Honolulu", -10),
    "anchorage":       ("America/Anchorage", -9), "mexico city": ("America/Mexico_City", -6),
    "sao paulo":       ("America/Sao_Paulo", -3), "rio de janeiro": ("America/Sao_Paulo", -3),
    "buenos aires":    ("America/Argentina/Buenos_Aires", -3), "santiago": ("America/Santiago", -4),
    "lima":            ("America/Lima", -5), "bogota": ("America/Bogota", -5),
    "london":          ("Europe/London", 0), "dublin": ("Europe/Dublin", 0),
    "lisbon":          ("Europe/Lisbon", 0), "madrid": ("Europe/Madrid", 1),
    "paris":           ("Europe/Paris", 1), "berlin": ("Europe/Berlin", 1),
    "munich":          ("Europe/Berlin", 1), "rome": ("Europe/Rome", 1),
    "milan":           ("Europe/Rome", 1), "amsterdam": ("Europe/Amsterdam", 1),
    "brussels":        ("Europe/Brussels", 1), "vienna": ("Europe/Vienna", 1),
    "prague":          ("Europe/Prague", 1), "warsaw": ("Europe/Warsaw", 1),
    "stockholm":       ("Europe/Stockholm", 1), "copenhagen": ("Europe/Copenhagen", 1),
    "oslo":            ("Europe/Oslo", 1), "zurich": ("Europe/Zurich", 1),
    "geneva":          ("Europe/Zurich", 1), "budapest": ("Europe/Budapest", 1),
    "athens":          ("Europe/Athens", 2), "helsinki": ("Europe/Helsinki", 2),
    "kyiv":            ("Europe/Kyiv", 2), "bucharest": ("Europe/Bucharest", 2),
    "istanbul":        ("Europe/Istanbul", 3), "cairo": ("Africa/Cairo", 2),
    "johannesburg":    ("Africa/Johannesburg", 2), "lagos": ("Africa/Lagos", 1),
    "nairobi":         ("Africa/Nairobi", 3), "moscow": ("Europe/Moscow", 3),
    "jerusalem":       ("Asia/Jerusalem", 2), "riyadh": ("Asia/Riyadh", 3),
    "dubai":           ("Asia/Dubai", 4), "tehran": ("Asia/Tehran", 3.5),
    "karachi":         ("Asia/Karachi", 5), "mumbai": ("Asia/Kolkata", 5.5),
    "delhi":           ("Asia/Kolkata", 5.5), "kolkata": ("Asia/Kolkata", 5.5),
    "dhaka":           ("Asia/Dhaka", 6), "bangkok": ("Asia/Bangkok", 7),
    "jakarta":         ("Asia/Jakarta", 7), "ho chi minh city": ("Asia/Ho_Chi_Minh", 7),
    "singapore":       ("Asia/Singapore", 8), "hong kong": ("Asia/Hong_Kong", 8),
    "beijing":         ("Asia/Shanghai", 8), "shanghai": ("Asia/Shanghai", 8),
    "taipei":          ("Asia/Taipei", 8), "manila": ("Asia/Manila", 8),
    "kuala lumpur":    ("Asia/Kuala_Lumpur", 8), "perth": ("Australia/Perth", 8),
    "seoul":           ("Asia/Seoul", 9), "tokyo": ("Asia/Tokyo", 9),
    "sydney":          ("Australia/Sydney", 10), "melbourne": ("Australia/Melbourne", 10),
    "brisbane":        ("Australia/Brisbane", 10), "auckland": ("Pacific/Auckland", 12),
}

# Spoken and typed spellings of the same city.
_ALIASES: dict[str, str] = {
    "nyc": "new york", "new york city": "new york", "washington": "washington dc",
    "dc": "washington dc", "la": "los angeles", "sf": "san francisco",
    "frisco": "san francisco", "bombay": "mumbai", "new delhi": "delhi",
    "saigon": "ho chi minh city", "hcmc": "ho chi minh city", "rio": "rio de janeiro",
    "peking": "beijing", "kyiv": "kyiv", "kiev": "kyiv", "kolkata": "kolkata",
    "calcutta": "kolkata", "bombay ": "mumbai", "munchen": "munich",
    "koln": "berlin", "sao paulo": "sao paulo", "sāo paulo": "sao paulo",
}

_TIME_RE = re.compile(r"^(\d{1,2})(?::(\d{2}))?\s*([ap]\.?m\.?)?$")


def _norm(text: str) -> str:
    text = re.sub(r"\s+", " ", str(text).strip().lower())
    return _ALIASES.get(text, text)


def _lookup(name: str) -> str | None:
    return _norm(name) if _norm(name) in _CITIES else None


def _label(key: str) -> str:
    return key.title()


def _zone_for(city_key: str):
    """(ZoneInfo | None, standard offset hours) for a known city key."""
    zone_name, std = _CITIES[city_key]
    if ZoneInfo is not None:
        try:
            return ZoneInfo(zone_name), std
        except Exception:
            pass
    return None, std


def _parse_time(text: str):
    """'9', '9:30 pm', '14:30' → (hour 0-23, minute). None when not a time."""
    m = _TIME_RE.match(str(text).strip().lower())
    if not m:
        return None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    ampm = (m.group(3) or "").replace(".", "")
    if minute > 59:
        return None
    if ampm in ("am", "pm"):
        if not 1 <= hour <= 12:
            return None
        return hour % 12 + (12 if ampm == "pm" else 0), minute
    return (hour, minute) if 0 <= hour <= 23 else None


def _offset_hours(dt: datetime, std: float, zone) -> float:
    if zone is not None:
        off = dt.utcoffset()
        if off is not None:
            return off.total_seconds() / 3600.0
    return std


def _fmt_offset(hours: float) -> str:
    sign = "+" if hours >= 0 else "-"
    hours = abs(hours)
    whole = int(hours)
    minutes = int(round((hours - whole) * 60))
    if minutes == 60:
        whole, minutes = whole + 1, 0
    return f"UTC{sign}{whole}" + (f":{minutes:02d}" if minutes else "")


def _now(city_key: str, at_utc: datetime | None = None) -> str:
    at_utc = at_utc or datetime.now(timezone.utc)
    zone, std = _zone_for(city_key)
    local = at_utc.astimezone(zone) if zone is not None else None
    offset = _offset_hours(local or at_utc, std, zone)
    if local is not None:
        stamp = local.strftime("%I:%M %p").lstrip("0")
        date_part = local.strftime("%A, %B %d")
        return (f"It's {stamp} on {date_part} in {_label(city_key)} "
                f"({_fmt_offset(offset)}).")
    local_std = at_utc.astimezone(timezone(timedelta(hours=std)))
    stamp = local_std.strftime("%I:%M %p").lstrip("0")
    date_part = local_std.strftime("%A, %B %d")
    return (f"It's about {stamp} on {date_part} in {_label(city_key)} "
            f"({_fmt_offset(offset)}, standard time — daylight saving not "
            f"checked on this machine).")


def _convert(hour: int, minute: int, from_key: str, to_key: str,
             at_utc: datetime | None = None):
    """((target_datetime, is_approx), error_or_None)."""
    at_utc = at_utc or datetime.now(timezone.utc)
    from_zone, from_std = _zone_for(from_key)
    to_zone, to_std = _zone_for(to_key)
    if from_zone is not None and to_zone is not None:
        local_now = at_utc.astimezone(from_zone)
        local = local_now.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return local.astimezone(to_zone), False, None
    # Fallback: standard offsets over the from-city's current date.
    base = (at_utc.astimezone(timezone(timedelta(hours=from_std)))
            if from_zone is None else at_utc.astimezone(from_zone))
    wall = base.replace(hour=hour, minute=minute, second=0, microsecond=0,
                        tzinfo=timezone(timedelta(hours=from_std)))
    return (wall.astimezone(timezone.utc)
                .astimezone(timezone(timedelta(hours=to_std))), True, None)


def _difference(from_key: str, to_key: str, at_utc: datetime | None = None) -> str:
    at_utc = at_utc or datetime.now(timezone.utc)
    from_zone, from_std = _zone_for(from_key)
    to_zone, to_std = _zone_for(to_key)
    from_off = _offset_hours(at_utc.astimezone(from_zone) if from_zone else at_utc,
                             from_std, from_zone)
    to_off = _offset_hours(at_utc.astimezone(to_zone) if to_zone else at_utc,
                           to_std, to_zone)
    diff = round(to_off - from_off, 2)
    approx = from_zone is None or to_zone is None
    if diff == 0:
        body = f"{_label(to_key)} is on the same clock as {_label(from_key)}"
    else:
        ahead = "ahead of" if diff > 0 else "behind"
        hours = abs(diff)
        whole = int(hours)
        minutes = int(round((hours - whole) * 60))
        span = f"{whole} hours" + (f" {minutes} minutes" if minutes else "")
        body = f"{_label(to_key)} is {span} {ahead} {_label(from_key)}"
    return body + (" (standard time — daylight saving not checked on this "
                   "machine)." if approx else ".")


def world_clock(parameters: dict) -> str:
    expr = str((parameters or {}).get("expression", "")).strip()
    if not expr:
        return f"No request given. {_HELP}"
    low = re.sub(r"^convert\s+", "", _norm(expr))

    m = re.match(r"time difference between (.+?) and (.+)", low)
    if m:
        a, b = _lookup(m.group(1)), _lookup(m.group(2))
        if not a or not b:
            return f"I don't know one of those cities. {_HELP}"
        return _difference(a, b)

    m = re.match(r"(?:what(?:'s| is) the |current )?time (?:in|at) (.+)", low)
    if not m:
        m = re.match(r"(.+?) time$", low)
    if m and _lookup(m.group(1)):
        return _now(_lookup(m.group(1)))

    # "9am new york to london": the time token comes first.
    m = re.match(r"(\d{1,2}(?::\d{2})?\s*[ap]\.?m\.?)\s+(.+)", low)
    if m:
        parsed = _parse_time(m.group(1))
        if parsed:
            parts = re.split(r"\s+to\s+", m.group(2))
            if len(parts) == 2:
                a, b = _lookup(parts[0]), _lookup(parts[1])
                if a and b:
                    target, approx, _err = _convert(*parsed, a, b)
                    stamp = target.strftime("%I:%M %p").lstrip("0")
                    date_part = target.strftime("%A, %B %d")
                    off = _offset_hours(target, _CITIES[b][1],
                                        _zone_for(b)[0])
                    note = (" (approximate, standard time)" if approx
                            else f" ({_fmt_offset(off)})")
                    return (f"{m.group(1).strip()} in {_label(a)} is {stamp} "
                            f"in {_label(b)} on {date_part}{note}.")
        return _HELP if not parsed else f"I don't know one of those cities. {_HELP}"

    return f"I couldn't read that as a clock question. {_HELP}"


TOOL = {
    "name": "world_clock",
    "description": (
        "Exact on-device world clock and time-zone converter. Use for 'time "
        "in tokyo', 'what time is it in new york', 'time difference between "
        "london and tokyo' and conversions like '9am new york to london'. "
        "Instant and exact — never guess a city's hour yourself. Date "
        "differences ('days between ...') stay with the calculator."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "expression": {
                "type": "STRING",
                "description": ("The clock question: 'time in tokyo', "
                                "'time difference between london and tokyo', "
                                "'9am new york to london'")
            },
        },
        "required": ["expression"],
    },
    "handler": world_clock,
}
