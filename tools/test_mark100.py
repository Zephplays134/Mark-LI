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


if __name__ == "__main__":
    unittest.main()
