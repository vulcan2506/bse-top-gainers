"""Tests for the caching/stale-data behaviour of GainersService."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scraper import GainersService  # noqa: E402


def _payload(name: str) -> dict:
    return {
        "rows": [
            {
                "code": "500000",
                "symbol": "TEST",
                "name": name,
                "group": "B",
                "ltp": 100.0,
                "change": 1.0,
                "pct_change": 1.0,
                "url": "",
            }
        ],
        "count": 1,
        "fetched_at": "2026-12-09T11:00:00+05:30",
        "source_url": "https://www.bseindia.com/",
        "source": "dom",
    }


class FakeScraper:
    def __init__(self, calls: list, name: str = "Live Co", error: Exception | None = None):
        self.calls = calls
        self.name = name
        self.error = error

    def scrape(self):
        self.calls.append(1)
        if self.error:
            raise self.error
        return _payload(self.name)


class GainersServiceTests(unittest.TestCase):
    def test_cache_reuses_result(self):
        calls: list = []
        service = GainersService(
            ttl_seconds=60,
            scraper_factory=lambda: FakeScraper(calls),
        )
        first = service.get()
        second = service.get()
        self.assertEqual(len(calls), 1)
        self.assertFalse(first["cached"])
        self.assertTrue(second["cached"])
        self.assertEqual(second["rows"][0]["name"], "Live Co")

    def test_force_refresh_is_rate_limited(self):
        calls: list = []
        service = GainersService(
            ttl_seconds=60,
            min_force_interval=60,
            scraper_factory=lambda: FakeScraper(calls),
        )
        service.get()
        result = service.get(force=True)
        self.assertEqual(len(calls), 1)
        self.assertTrue(result["cached"])

    def test_stale_cache_is_served_when_refresh_fails(self):
        calls: list = []
        state = {"fail": False}

        def factory():
            return FakeScraper(
                calls,
                error=RuntimeError("blocked") if state["fail"] else None,
            )

        service = GainersService(ttl_seconds=0, min_force_interval=0, scraper_factory=factory)
        service.get()
        state["fail"] = True
        result = service.get()
        self.assertTrue(result["cached"])
        self.assertTrue(result["stale"])
        self.assertIn("blocked", result["warning"])
        self.assertEqual(result["rows"][0]["name"], "Live Co")

    def test_error_is_raised_without_cache(self):
        service = GainersService(
            ttl_seconds=0,
            min_force_interval=0,
            scraper_factory=lambda: FakeScraper([], error=RuntimeError("no data")),
        )
        with self.assertRaises(RuntimeError):
            service.get()


if __name__ == "__main__":
    unittest.main()
