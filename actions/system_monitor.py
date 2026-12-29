"""
System Monitor — background metric checks with voice alert support.
Zero subprocess calls on all platforms — uses ctypes/pynvml/psutil/wmi only.
"""
import ctypes
import json
import platform
import threading
import time
from pathlib import Path

import psutil

_OS = platform.system()  # "Windows" | "Darwin" | "Linux"

DEFAULT_THRESHOLDS = {
    "cpu":  90.0,
    "ram":  90.0,
    "temp": 85.0,
    "gpu":  95.0,
}

_COOLDOWN   = 300
_CPU_STREAK = 3

# ── NVML DLL cache (Windows: nvml.dll, Linux: libnvidia-ml.so.1) ─────────────
_nvml_lib: object = None
_nvml_ok:  object = None   # None=untested  True=works  False=unavailable


def _nvml_gpu() -> float:
    """GPU utilisation via NVML — zero subprocess on all platforms."""
    global _nvml_lib, _nvml_ok
    if _nvml_ok is False:
        return -1.0
    try:
        class _Util(ctypes.Structure):
            _fields_ = [("gpu", ctypes.c_uint), ("memory", ctypes.c_uint)]

        if _nvml_lib is None:
            if _OS == "Windows":
                candidates = ("nvml", r"C:\Windows\System32\nvml.dll")
                _load = ctypes.WinDLL
            else:
                candidates = (
                    "libnvidia-ml.so.1",
                    "libnvidia-ml.so",
                    "libnvidia-ml.dylib",
                )
                _load = ctypes.CDLL
            for name in candidates:
                try:
                    lib = _load(name)
                    lib.nvmlInit_v2()
                    _nvml_lib = lib
                    break
                except Exception:
                    continue

        if _nvml_lib is None:
            _nvml_ok = False
            return -1.0

        dev = ctypes.c_void_p()
        _nvml_lib.nvmlDeviceGetHandleByIndex_v2(0, ctypes.byref(dev))
        u = _Util()
        _nvml_lib.nvmlDeviceGetUtilizationRates(dev, ctypes.byref(u))
        _nvml_ok = True
        return float(u.gpu)
    except Exception:
        _nvml_ok = False
        return -1.0


def _get_gpu_usage() -> float:
    # pynvml — subprocess-free, works everywhere if installed
    try:
        import pynvml  # type: ignore
        pynvml.nvmlInit()
        h = pynvml.nvmlDeviceGetHandleByIndex(0)
        return float(pynvml.nvmlDeviceGetUtilizationRates(h).gpu)
    except Exception:
        pass

    return _nvml_gpu()


def _get_cpu_temp() -> float:
    # psutil — works on Linux; occasionally Windows with proper drivers
    try:
        temps = psutil.sensors_temperatures()
        for name in ["coretemp", "k10temp", "cpu_thermal", "acpitz",
                     "cpu-thermal", "zenpower", "it8688"]:
            if name in temps and temps[name]:
                return temps[name][0].current
        for entries in temps.values():
            if entries:
                return entries[0].current
    except Exception:
        pass

    # Windows: wmi module (pure Python COM, zero subprocess)
    if _OS == "Windows":
        try:
            import wmi  # type: ignore
            w = wmi.WMI(namespace="root/wmi")
            tz = w.MSAcpi_ThermalZoneTemperature()
            if tz:
                return (tz[0].CurrentTemperature / 10.0) - 273.15
        except Exception:
            pass

    return -1.0


_STATUS_CACHE: dict | None = None
_STATUS_CACHE_AT = 0.0
_STATUS_LOCK = threading.Lock()


def _status_cache_seconds() -> float:
    """MARK 100 R3: cache window for status snapshots, 0 disables (config
    "mark100": {"system_status_cache_seconds": N})."""
    try:
        base = Path(__file__).resolve().parent.parent
        cfg = json.loads((base / "config" / "api_keys.json").read_text(encoding="utf-8"))
        return max(0.0, float(((cfg.get("mark100") or {}).get("system_status_cache_seconds", 5))))
    except Exception:
        return 5.0


# MARK 100 R5: sensor probes are the slow side of a fast loop.
#   _get_gpu_usage() re-initialises the NVML handle on every call, and
#   _get_cpu_temp() on Windows builds a fresh WMI COM object per call. Both sit
#   inside SystemMonitor.check(), which runs on a timer, so a monitoring session
#   re-paid that setup cost every tick to read a temperature that moves on the
#   scale of tens of seconds. Both probes now share a short TTL cache; config
#   "mark100": {"sensor_probe_cache_seconds": N}, 0 restores probe-per-call.
_PROBE_CACHE: dict[str, tuple[float, float]] = {}
_PROBE_LOCK = threading.Lock()


def _probe_cache_seconds() -> float:
    """TTL for cached temperature / GPU readings, seconds. 0 disables."""
    try:
        base = Path(__file__).resolve().parent.parent
        cfg = json.loads((base / "config" / "api_keys.json").read_text(encoding="utf-8"))
        return max(0.0, float(((cfg.get("mark100") or {}).get("sensor_probe_cache_seconds", 5))))
    except Exception:
        return 5.0


def _cached_probe(key: str, fn) -> float:
    """Read a slow sensor through the TTL cache. Cache disabled -> straight call."""
    ttl = _probe_cache_seconds()
    now = time.monotonic()
    if ttl > 0:
        with _PROBE_LOCK:
            hit = _PROBE_CACHE.get(key)
            if hit is not None and now - hit[0] < ttl:
                return hit[1]
    value = fn()
    if ttl > 0:
        with _PROBE_LOCK:
            _PROBE_CACHE[key] = (now, value)
    return value


_CPU_PRIMED = False


def _cpu_percent_fast() -> float:
    """MARK 100 R5: the status probe no longer blocks on CPU.

    psutil.cpu_percent(interval=0.2) busy-waits 200 ms to build a delta window.
    The first status read keeps one short blocking sample to prime psutil's
    counters (an unprimed interval=None read returns 0.0, which would read as
    an idle machine). Every later read is a dictionary lookup away: counters
    were updated by the prime, so interval=None returns a real percentage and
    costs microseconds. The status cache above already absorbs bursts; this
    removes the 200 ms from the cache misses themselves.
    """
    global _CPU_PRIMED
    if _CPU_PRIMED:
        return psutil.cpu_percent(interval=None)
    # The prime is worth 100 ms once per process; two threads racing here only
    # risk paying it twice, never a wrong reading, so no lock is spent on it.
    value = psutil.cpu_percent(interval=0.1)
    _CPU_PRIMED = True
    return value


def _compute_system_status() -> dict:
    """Snapshot of current system metrics for the system_status tool."""
    cpu  = _cpu_percent_fast()
    ram  = psutil.virtual_memory()
    temp = _cached_probe("cpu_temp", _get_cpu_temp)
    gpu  = _cached_probe("gpu_usage", _get_gpu_usage)

    boot_time   = psutil.boot_time()
    uptime_secs = time.time() - boot_time
    uptime_h    = int(uptime_secs // 3600)
    uptime_m    = int((uptime_secs % 3600) // 60)

    return {
        "cpu_percent":   round(cpu, 1),
        "ram_percent":   round(ram.percent, 1),
        "ram_used_gb":   round(ram.used   / 1024 ** 3, 1),
        "ram_total_gb":  round(ram.total  / 1024 ** 3, 1),
        "cpu_temp_c":    round(temp, 1) if temp > 0 else None,
        "gpu_percent":   round(gpu,  1) if gpu  >= 0 else None,
        "uptime":        f"{uptime_h}h {uptime_m}m",
        "process_count": len(psutil.pids()),
    }


def get_system_status() -> dict:
    """Cached wrapper (MARK 100 R3): a burst of status asks costs one probe,
    not one per ask. Config "mark100": {"system_status_cache_seconds": N}, 0 disables."""
    global _STATUS_CACHE, _STATUS_CACHE_AT
    ttl = _status_cache_seconds()
    now = time.monotonic()
    if ttl > 0:
        with _STATUS_LOCK:
            if _STATUS_CACHE is not None and now - _STATUS_CACHE_AT < ttl:
                return dict(_STATUS_CACHE)
    snapshot = _compute_system_status()
    if ttl > 0:
        with _STATUS_LOCK:
            _STATUS_CACHE, _STATUS_CACHE_AT = dict(snapshot), time.monotonic()
    return dict(snapshot)


class SystemMonitor:
    """
    Stateful monitor — cooldown state persists across session reconnections.
    Call check() periodically; returns a [SYSTEM_ALERT] string or None.
    """

    def __init__(self, thresholds: dict | None = None):
        self.thresholds   = {**DEFAULT_THRESHOLDS, **(thresholds or {})}
        self._last_alert: dict[str, float] = {}
        self._cpu_streak  = 0

    def _can_alert(self, key: str) -> bool:
        return (time.monotonic() - self._last_alert.get(key, 0)) > _COOLDOWN

    def _record(self, key: str):
        self._last_alert[key] = time.monotonic()

    def check(self) -> str | None:
        try:
            cpu  = psutil.cpu_percent(interval=None)
            ram  = psutil.virtual_memory().percent
            temp = _cached_probe("cpu_temp", _get_cpu_temp)
            gpu  = _cached_probe("gpu_usage", _get_gpu_usage)
        except Exception:
            return None

        alerts: list[str] = []

        if cpu >= self.thresholds["cpu"]:
            self._cpu_streak += 1
            if self._cpu_streak >= _CPU_STREAK and self._can_alert("cpu"):
                alerts.append(
                    f"[SYSTEM_ALERT] CPU usage has been critically high ({cpu:.0f}%) "
                    "for several seconds. Warn the user in their language and suggest "
                    "closing heavy applications."
                )
                self._record("cpu")
                self._cpu_streak = 0
        else:
            self._cpu_streak = 0

        if ram >= self.thresholds["ram"] and self._can_alert("ram"):
            alerts.append(
                f"[SYSTEM_ALERT] RAM is at {ram:.0f}% — nearly exhausted. "
                "Warn the user in their language and suggest freeing memory."
            )
            self._record("ram")

        if temp > 0 and temp >= self.thresholds["temp"] and self._can_alert("temp"):
            alerts.append(
                f"[SYSTEM_ALERT] CPU temperature is {temp:.0f}°C — above the safe limit. "
                "Warn the user in their language and advise reducing system load "
                "or checking cooling."
            )
            self._record("temp")

        if gpu >= 0 and gpu >= self.thresholds["gpu"] and self._can_alert("gpu"):
            alerts.append(
                f"[SYSTEM_ALERT] GPU load is at {gpu:.0f}%. "
                "Briefly inform the user in their language."
            )
            self._record("gpu")

        return " ".join(alerts) if alerts else None
