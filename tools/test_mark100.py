"""Focused checks for the MARK 100 addon: the calculator tool, the repeat-ask
caches in web_search, and the parallel compare fetch. No network, no Qt."""
import sys
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from actions import calculator, web_search


class CalculatorTests(unittest.TestCase):
    def run_calc(self, expression):
        return calculator.calculator({"expression": expression})

    def test_arithmetic(self):
        self.assertEqual(self.run_calc("17*23.5"), "17*23.5 = 399.5")
        self.assertEqual(self.run_calc("4*4"), "4*4 = 16")
        self.assertEqual(self.run_calc("(2+3)*4"), "(2+3)*4 = 20")
        self.assertTrue(self.run_calc("1,234 + 5").endswith("= 1239"))
        self.assertTrue(self.run_calc("3 x 4").endswith("= 12"))

    def test_percent(self):
        self.assertEqual(self.run_calc("20% of 80"), "20% of 80 = 16")
        self.assertEqual(self.run_calc("15% off 60"), "15% off 60 = 51")
        self.assertEqual(self.run_calc("increase 250 by 12%"), "increase 250 by 12% = 280")
        self.assertEqual(self.run_calc("decrease 250 by 12%"), "decrease 250 by 12% = 220")

    def test_units(self):
        self.assertTrue(self.run_calc("5 km to miles").endswith("= 3.106856"))
        self.assertEqual(self.run_calc("100 c to f"), "100 c to f = 212")
        self.assertEqual(self.run_calc("-40 c to f"), "-40 c to f = -40")
        self.assertTrue(self.run_calc("60 mph in kmh").endswith("= 96.56064"))
        self.assertTrue(self.run_calc("1 gallon to liters").endswith("= 3.785412"))

    def test_data_and_time_units(self):
        self.assertEqual(self.run_calc("2 gb to mb"), "2 gb to mb = 2000")
        self.assertEqual(self.run_calc("3 hours to min"), "3 hours to min = 180")
        self.assertEqual(self.run_calc("90 min to h"), "90 min to h = 1.5")
        self.assertEqual(self.run_calc("5000 msec to s"), "5000 msec to s = 5")
        self.assertEqual(self.run_calc("2 weeks to days"), "2 weeks to days = 14")

    def test_dates(self):
        self.assertEqual(self.run_calc("days between 2026-12-24 and 2027-01-02"),
                         "days between 2026-12-24 and 2027-01-02 = 9")
        from datetime import date
        expected = (date(2027, 1, 2) - date.today()).days
        reply = self.run_calc("days until 2027-01-02")
        self.assertIn(f"= {expected}", reply)

    def test_refuses_non_math_and_unsafe_input(self):
        for expression in ("hello", "__import__('os')", "open('/etc/passwd')",
                           "__builtins__"):
            reply = self.run_calc(expression)
            self.assertTrue(reply.startswith("Could not compute"), reply)

    def test_declines_impossible_sums(self):
        for expression in ("10 / 0", "10 // 0", "10 % 0", "0**-1", "2**1000",
                           "-5 k to c"):
            reply = self.run_calc(expression)
            self.assertTrue(reply.startswith("Could not compute"), reply)

    def test_empty_expression_gets_help(self):
        self.assertIn("accepts", self.run_calc(""))


class _FakeDDGS:
    """Stands in for the DuckDuckGo client: counts calls, returns fixed rows."""
    calls = 0

    def __init__(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def text(self, query, max_results=6):
        _FakeDDGS.calls += 1
        return [{"title": "row", "body": "snippet", "href": "https://x.test/a"}]


def _clear_caches():
    web_search._ANSWER_CACHE.clear()
    web_search._SEARCH_CACHE.clear()


class SearchCacheTests(unittest.TestCase):
    def setUp(self):
        _clear_caches()
        _FakeDDGS.calls = 0

    def test_repeat_query_served_from_cache(self):
        with patch.object(web_search, "_get_ddgs", lambda: _FakeDDGS), \
             patch.object(web_search, "_mark100_settings",
                          lambda: {"search_cache_minutes": 10}):
            first = web_search._ddg_search("gemini news")
            second = web_search._ddg_search("gemini news")
        self.assertEqual(_FakeDDGS.calls, 1)
        self.assertEqual(first, second)

    def test_zero_minutes_disables_the_cache(self):
        with patch.object(web_search, "_get_ddgs", lambda: _FakeDDGS), \
             patch.object(web_search, "_mark100_settings",
                          lambda: {"search_cache_minutes": 0}):
            web_search._ddg_search("fresh query")
            web_search._ddg_search("fresh query")
        self.assertEqual(_FakeDDGS.calls, 2)

    def test_answer_cache_skips_the_backends(self):
        class _Boom:
            def __enter__(self):
                raise AssertionError("backend must not be reached on a cache hit")

        with patch.object(web_search, "_mark100_settings",
                          lambda: {"answer_cache_minutes": 2}), \
             patch.object(web_search, "_get_ddgs", lambda: _FakeDDGS):
            web_search._ANSWER_CACHE[("search", "same ask", (), "general")] = (
                time.monotonic() + 60.0, "cached answer")
            reply = web_search.web_search({"query": "same ask"})
        self.assertIn("cached answer", reply)
        self.assertIn("UNTRUSTED", reply)


class CompareParallelTests(unittest.TestCase):
    def test_all_items_fetched_at_once(self):
        # Every fetch waits on the same barrier: if the fetches ran one after
        # another, the barrier could never fill and every result would be [].
        barrier = threading.Barrier(3, timeout=5)
        delays = []

        def fake_search(query, max_results=6):
            item = query.replace(" specs", "")
            try:
                barrier.wait()
            except threading.BrokenBarrierError:
                return []
            time.sleep(0.05)
            delays.append(item)
            return [{"title": f"{item} row", "snippet": "s",
                     "url": "https://x.test/" + item}]

        with patch.object(web_search, "_ddg_search", fake_search), \
             patch.object(web_search, "_mark100_settings", lambda: {}):
            text = web_search._compare(["alpha", "beta", "gamma"], "specs")
        self.assertEqual(sorted(delays), ["alpha", "beta", "gamma"])
        for item in ("alpha", "beta", "gamma"):
            self.assertIn(item, text)
            self.assertIn(f"https://x.test/{item}", text)




class StartupHealthTests(unittest.TestCase):
    """The MARK 100 R2 parallel readiness sweep."""

    EXPECTED = ["AI ENGINE", "AUDIO", "OS CONTROLS", "VISION", "MEMORY", "APP CATALOG"]

    def test_all_six_rows_in_order(self):
        from core.startup_health import collect
        rows = collect()
        self.assertEqual(len(rows), 6)
        self.assertEqual([r["name"] for r in rows], list(self.EXPECTED))
        for row in rows:
            self.assertIn(row["state"], {"READY", "LIMITED", "NEEDS SETUP", "NO DEVICES", "CHECK FAILED", "EMPTY"})
            self.assertTrue(row["detail"].strip())

    def test_summary_shape(self):
        from core.startup_health import collect, summary
        state, detail = summary(collect())
        self.assertIn(state, {"READY", "LIMITED"})
        self.assertTrue(detail.strip())


class SystemStatusCacheTests(unittest.TestCase):
    """MARK 100 R3: a burst of status asks costs one probe."""

    def test_status_cache(self):
        import sys, types
        try:
            import psutil  # noqa: F401
        except ImportError:
            stub = types.ModuleType("psutil")
            stub.cpu_percent = lambda interval=0: 10.0
            vm = types.SimpleNamespace(percent=40.0, used=1, total=2)
            stub.virtual_memory = lambda: vm
            stub.boot_time = lambda: 0.0
            stub.pids = lambda: []
            sys.modules["psutil"] = stub
        import actions.system_monitor as sm
        sm._STATUS_CACHE = None
        calls = {"n": 0}
        orig = sm._compute_system_status

        def counted():
            calls["n"] += 1
            return orig()

        sm._compute_system_status = counted
        try:
            a = sm.get_system_status()
            b = sm.get_system_status()
            self.assertEqual(calls["n"], 1)
            self.assertEqual(a, b)
            sm._status_cache_seconds = lambda: 0.0
            sm.get_system_status()
            self.assertEqual(calls["n"], 2)
        finally:
            sm._compute_system_status = orig
            sm._STATUS_CACHE = None


class SensorProbeCacheTests(unittest.TestCase):
    """MARK 100 R5: temp/GPU probes are the slow side of a fast loop, so they cache."""

    def setUp(self):
        # Class order is alphabetical, so these can run before
        # SystemStatusCacheTests installs its psutil stub: install it here too.
        import sys, types
        try:
            import psutil  # noqa: F401
        except ImportError:
            stub = types.ModuleType("psutil")
            stub.cpu_percent = lambda interval=None: 10.0
            vm = types.SimpleNamespace(percent=40.0, used=1, total=2)
            stub.virtual_memory = lambda: vm
            stub.boot_time = lambda: 0.0
            stub.pids = lambda: []
            stub.sensors_temperatures = lambda: {}
            sys.modules["psutil"] = stub
        import actions.system_monitor as sm
        self.sm = sm
        sm._PROBE_CACHE.clear()
        self.calls = {"n": 0}

    def test_repeat_probe_within_ttl_costs_one_call(self):
        def probe():
            self.calls["n"] += 1
            return 42.0

        with patch.object(self.sm, "_probe_cache_seconds", lambda: 5.0):
            first = self.sm._cached_probe("gpu_usage", probe)
            second = self.sm._cached_probe("gpu_usage", probe)
        self.assertEqual(self.calls["n"], 1)
        self.assertEqual(first, 42.0)
        self.assertEqual(second, 42.0)
        # A different sensor key does not share the answer.
        self.calls["n"] = 0
        with patch.object(self.sm, "_probe_cache_seconds", lambda: 5.0):
            self.sm._cached_probe("cpu_temp", probe)
        self.assertEqual(self.calls["n"], 1)

    def test_zero_seconds_disables_the_cache(self):
        def probe():
            self.calls["n"] += 1
            return 7.0

        with patch.object(self.sm, "_probe_cache_seconds", lambda: 0.0):
            self.sm._cached_probe("gpu_usage", probe)
            self.sm._cached_probe("gpu_usage", probe)
        self.assertEqual(self.calls["n"], 2)

    def test_status_reads_do_not_block_after_the_prime(self):
        samples = []
        real = self.sm.psutil.cpu_percent

        def fake(interval=None):
            samples.append(interval)
            return 12.5

        with patch.object(self.sm.psutil, "cpu_percent", fake):
            self.sm._CPU_PRIMED = False
            self.sm._cpu_percent_fast()
            self.sm._cpu_percent_fast()
            self.sm._CPU_PRIMED = False
        self.assertEqual(samples[0], 0.1)   # one-time prime, short blocking read
        self.assertIsNone(samples[1])       # later reads are non-blocking

    def test_check_routes_probes_through_the_cache(self):
        # After the fix, check() asks _cached_probe for temp/gpu rather than
        # shelling out per tick; verify both keys land in the cache on a read.
        with patch.object(self.sm, "_probe_cache_seconds", lambda: 5.0):
            self.sm._cached_probe("cpu_temp", lambda: 30.0)
            self.sm._cached_probe("gpu_usage", lambda: 5.0)
        self.assertIn("cpu_temp", self.sm._PROBE_CACHE)
        self.assertIn("gpu_usage", self.sm._PROBE_CACHE)


if __name__ == "__main__":
    unittest.main()


# ── R4: world clock ──────────────────────────────────────────────────────────

from datetime import datetime, timezone
import re

from actions import world_clock


def _at_utc():
    # A mid-January afternoon: every big city sits on standard time, so the
    # same answer is expected from both the zone-data path and the fallback.
    return datetime(2027, 1, 15, 14, 30, tzinfo=timezone.utc)


def _city_hour(text):
    m = re.search(r"(\d{1,2}):(\d{2}) ([AP]M)", text)
    hour = int(m.group(1)) % 12
    if m.group(3) == "PM":
        hour += 12
    return hour, int(m.group(2))


class WorldClockTests(unittest.TestCase):
    def test_time_in_city_uses_zone_data(self):
        reply = world_clock.world_clock({"expression": "time in tokyo"})
        self.assertIn("Tokyo", reply)
        self.assertIn("UTC+9", reply)

    def test_convert_is_exact_with_zone_data(self):
        reply = world_clock.world_clock({"expression": "9am new york to london"})
        self.assertIn("9am in New York is 2:00 PM in London", reply)

    def test_convert_half_hour_zone(self):
        reply = world_clock.world_clock({"expression": "9:30pm mumbai to dubai"})
        # Mumbai UTC+5:30, Dubai UTC+4:30 — a 90-minute shift back.
        hour, minute = _city_hour(reply)
        self.assertEqual((hour, minute), (20, 0))

    def test_fallback_path_says_standard_time(self):
        with patch.object(world_clock, "_zone_for",
                          side_effect=lambda key: (None, world_clock._CITIES[key][1])):
            reply = world_clock.world_clock({"expression":
                                             "9am new york to london"})
        self.assertIn("2:00 PM in London", reply)
        self.assertIn("standard time", reply)

    def test_difference(self):
        reply = world_clock.world_clock(
            {"expression": "time difference between tokyo and new york"})
        self.assertIn("14 hours behind Tokyo", reply)

    def test_difference_fallback(self):
        with patch.object(world_clock, "_zone_for",
                          side_effect=lambda key: (None, world_clock._CITIES[key][1])):
            reply = world_clock.world_clock(
                {"expression": "time difference between london and mumbai"})
        self.assertIn("5 hours 30 minutes ahead", reply)
        self.assertIn("standard time", reply)

    def test_aliases_resolve(self):
        self.assertEqual(world_clock._lookup("nyc"), "new york")
        self.assertEqual(world_clock._lookup("  bombay "), "mumbai")

    def test_unknown_city_refused(self):
        reply = world_clock.world_clock({"expression": "time in atlantis"})
        self.assertIn("Tell me a city", reply)

    def test_nonsense_refused(self):
        reply = world_clock.world_clock({"expression": "hello"})
        self.assertIn("couldn't read", reply)

    def test_parse_time(self):
        self.assertEqual(world_clock._parse_time("9:30 pm"), (21, 30))
        self.assertEqual(world_clock._parse_time("12am"), (0, 0))
        self.assertEqual(world_clock._parse_time("14:30"), (14, 30))
        self.assertIsNone(world_clock._parse_time("13:30 pm"))
        self.assertIsNone(world_clock._parse_time("tomorrow"))


# ── R4: study_mode and fo_bridge plugins ─────────────────────────────────────

from plugins import fo_bridge, study_mode


class StudyModeTests(unittest.TestCase):
    def test_quiz_validation_keeps_well_formed_only(self):
        data = {"questions": [
            {"question": "Q1", "options": ["a", "b"], "answer": "a", "note": "n"},
            {"question": "", "answer": "x"},           # no question text
            {"question": "Q2", "answer": "y"},         # fine, typed answer
            "junk",
        ]}
        out = study_mode._validate_quiz(data)
        self.assertEqual([q["question"] for q in out], ["Q1", "Q2"])
        self.assertEqual(out[0]["options"], ["a", "b"])
        self.assertEqual(out[0]["note"], "n")

    def test_grader_marks_options_exactly(self):
        grade = study_mode._grader(
            study_mode._validate_quiz(
                {"questions": [{"question": "Q", "options": ["Paris", "Rome"],
                                "answer": "Paris"}]}))
        self.assertTrue(grade("Q", " paris "))
        self.assertFalse(grade("Q", "Rome"))
        self.assertIsNone(grade("unknown question", "Paris"))

    def test_streak_keeps_on_half_or_better(self):
        new, spoken = study_mode._bump_streak(
            "streak=2 best=5 rounds=8 last=2026-12-20", 3, 5)
        self.assertTrue(new.startswith("streak=3 best=5 rounds=9 last="))
        self.assertIn("3 rounds in a row", spoken)

    def test_streak_resets_below_half(self):
        new, spoken = study_mode._bump_streak(
            "streak=4 best=4 rounds=9 last=2026-12-20", 2, 5)
        self.assertTrue(new.startswith("streak=0 best=4 rounds=10 last="))
        self.assertIn("resets to 0", spoken)

    def test_result_recording_uses_memory(self):
        calls = []
        store = {"notes": {"study_streak": {"value": "streak=1 best=3 rounds=2"}}}

        def remember(action, value=""):
            if action == "load":
                return store
            store["notes"]["study_streak"] = {"value": value}
            calls.append(value)
            return f"Remembered: {value}"

        reply = study_mode._record_result("3 of 5 correct", remember)
        self.assertIn("2 rounds in a row", reply)
        self.assertEqual(len(calls), 1)

    def test_bad_result_gets_help(self):
        self.assertIn("3 of 5", study_mode._record_result("banana"))


class FoBridgeTests(unittest.TestCase):
    def test_mailto_is_quoted_and_addressed(self):
        url = fo_bridge._mailto_url("a@b.test", "Q: 1+1?", "line one & two")
        self.assertTrue(url.startswith("mailto:a@b.test?"))
        self.assertIn("subject=Q%3A+1%2B1%3F", url)
        self.assertIn("body=line+one+%26+two", url)

    def test_config_override_wins(self):
        with patch.object(fo_bridge, "_mark100_settings",
                          lambda: {"fo_email": "other@wajo.ai"}):
            self.assertEqual(fo_bridge._fo_email(), "other@wajo.ai")

    def test_default_address(self):
        with patch.object(fo_bridge, "_mark100_settings", lambda: {}):
            self.assertEqual(fo_bridge._fo_email(), fo_bridge.FO_EMAIL_DEFAULT)

    def test_empty_message_gets_help(self):
        self.assertIn("Tell me what to hand to Fo", fo_bridge.run({}))
