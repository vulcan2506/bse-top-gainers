"""
Live BSE India "Top Gainers" scraper.

The BSE market-watch page is an Angular single-page app: the HTML shell is
empty and the table is hydrated client-side after calls to BSE's internal
JSON endpoints. A plain `requests` call is rejected by Akamai, so this module
drives a real Chrome instance through Playwright, waits for the DOM to
hydrate, then traverses the rendered table with BeautifulSoup.

No financial-data wrapper libraries are used: everything comes from the
rendered DOM (the internal JSON response is only used as a fallback/enrichment
if a company's full name is missing from the table).
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from datetime import datetime, time as dtime
from typing import Any
from zoneinfo import ZoneInfo

from bs4 import BeautifulSoup
from playwright.sync_api import (
    Error as PlaywrightError,
    TimeoutError as PlaywrightTimeoutError,
    sync_playwright,
)

LOGGER = logging.getLogger("bse.scraper")

SOURCE_URL = (
    "https://www.bseindia.com/markets/equity/EQReports/"
    "mktwatchR.html?filter=gainer*all$all$"
)
IST = ZoneInfo("Asia/Kolkata")

USER_AGENT = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/148.0.0.0 Safari/537.36"
)

# Small, dependency-free stealth shim. It hides the most common headless
# fingerprints without patching the page's own behaviour.
STEALTH_SCRIPT = """
Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
Object.defineProperty(navigator, 'languages', {
  get: () => ['en-IN', 'en-US', 'en'],
});
Object.defineProperty(navigator, 'plugins', {
  get: () => [1, 2, 3, 4, 5],
});
window.chrome = window.chrome || { runtime: {} };
"""

CHROME_ARGS = [
    "--disable-blink-features=AutomationControlled",
    "--disable-dev-shm-usage",
    "--no-sandbox",
    "--disable-gpu",
    "--lang=en-IN",
]


class ScrapeError(RuntimeError):
    """Raised when live data could not be extracted from BSE."""


def _to_float(value: str | None) -> float | None:
    """Turn '1,234.50' or '+19.99' into a float."""
    if value is None:
        return None
    cleaned = re.sub(r"[^0-9.+-]", "", value.replace(",", ""))
    if cleaned in {"", ".", "+", "-"}:
        return None
    try:
        return float(cleaned)
    except ValueError:
        return None


def _cell_text(cell) -> str:
    return cell.get_text(" ", strip=True) if cell else ""


def _safe_url(url: str | None) -> str:
    """Only allow http(s) links through to the frontend."""
    url = (url or "").strip()
    return url if url.lower().startswith(("https://", "http://")) else ""


def _column_map(headers: list[str]) -> dict[str, int]:
    """Map BSE's table headers to field names, with positional fallbacks."""
    mapping: dict[str, int] = {
        "code": 0,
        "name": 1,
        "group": 2,
        "ltp": 3,
        "change": 4,
        "pct": 5,
    }
    for index, raw in enumerate(headers):
        header = raw.lower()
        if "security code" in header or "scrip code" in header:
            mapping["code"] = index
        elif "security name" in header or "company name" in header:
            mapping["name"] = index
        elif "group" in header:
            mapping["group"] = index
        elif "%" in header or "percent" in header:
            mapping["pct"] = index
        elif "ltp" in header or "last price" in header or "current price" in header:
            mapping["ltp"] = index
        elif "chg" in header or "change" in header:
            mapping["change"] = index
    return mapping


def _api_map(payload: dict[str, Any] | None) -> dict[str, dict[str, Any]]:
    if not payload:
        return {}
    rows = payload.get("Table") or payload.get("table") or []
    if not isinstance(rows, list):
        return {}
    return {str(row.get("scrip_cd", "")): row for row in rows if row.get("scrip_cd")}


def _row_from_api(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "code": str(row.get("scrip_cd", "")).strip(),
        "symbol": (row.get("scripname") or "").strip(),
        "name": (row.get("LONG_NAME") or row.get("scripname") or "").strip(),
        "group": (row.get("scrip_grp") or "").strip(),
        "ltp": _to_float(str(row.get("ltradert"))) if row.get("ltradert") is not None else None,
        "change": _to_float(str(row.get("change_val"))) if row.get("change_val") is not None else None,
        "pct_change": _to_float(str(row.get("change_percent"))) if row.get("change_percent") is not None else None,
        "url": _safe_url(row.get("URL")),
    }


def parse_gainers_table(
    table_html: str,
    api_payload: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    """Parse the rendered gainers table into clean records."""
    soup = BeautifulSoup(table_html, "html.parser")
    table = soup.find("table")
    if table is None:
        return []

    thead = table.find("thead")
    if thead is not None:
        header_cells = thead.find_all("th")
    else:
        first_row = table.find("tr")
        header_cells = first_row.find_all(["th", "td"]) if first_row else []

    headers = [_cell_text(cell) for cell in header_cells]
    columns = _column_map(headers)
    needed = max(columns.values())

    body_rows = table.select("tbody tr") or table.find_all("tr")[1:]
    api_rows = _api_map(api_payload)

    records: dict[str, dict[str, Any]] = {}
    for row in body_rows:
        cells = row.find_all("td")
        if len(cells) <= needed:
            continue

        code = _cell_text(cells[columns["code"]])
        if not code:
            continue

        name_cell = cells[columns["name"]]
        anchor = name_cell.find("a")
        symbol = _cell_text(anchor) if anchor else _cell_text(name_cell)
        # BSE stores the full company name in the cell's title attribute.
        name = (name_cell.get("title") or "").strip()
        if not name and anchor is not None:
            name = (anchor.get("title") or "").strip()
        name = name or symbol

        ltp = _to_float(_cell_text(cells[columns["ltp"]]))
        change = _to_float(_cell_text(cells[columns["change"]]))
        pct = _to_float(_cell_text(cells[columns["pct"]]))
        if ltp is None and pct is None:
            continue

        url = ""
        if anchor is not None:
            url = (anchor.get("href") or "").strip()
            if url.startswith("/"):
                url = "https://www.bseindia.com" + url
        url = _safe_url(url)

        api_row = api_rows.get(code)
        if api_row:
            long_name = (api_row.get("LONG_NAME") or "").strip()
            if long_name and (not name or name == symbol):
                name = long_name
            if not symbol:
                symbol = (api_row.get("scripname") or "").strip()
            if not url:
                url = _safe_url(api_row.get("URL"))

        record = {
            "code": code,
            "symbol": symbol or name,
            "name": name,
            "group": _cell_text(cells[columns["group"]]),
            "ltp": ltp,
            "change": change,
            "pct_change": pct,
            "url": url,
        }
        records.setdefault(code, record)

    parsed = list(records.values())
    parsed.sort(
        key=lambda item: (
            item["pct_change"] is not None,
            item["pct_change"] if item["pct_change"] is not None else float("-inf"),
        ),
        reverse=True,
    )
    return parsed


class BseScraper:
    """Headless-Chrome scraper for the BSE equity gainers table."""

    def __init__(
        self,
        headless: bool = True,
        timeout_ms: int = 60_000,
        attempts: int = 3,
    ) -> None:
        self.headless = headless
        self.timeout_ms = timeout_ms
        self.attempts = attempts

    # -- public API -----------------------------------------------------

    def scrape(self) -> dict[str, Any]:
        last_error: Exception | None = None
        for attempt in range(1, self.attempts + 1):
            try:
                return self._scrape_once()
            except Exception as exc:  # noqa: BLE001 - retry transient failures
                last_error = exc
                LOGGER.warning(
                    "BSE scrape attempt %d/%d failed: %s",
                    attempt,
                    self.attempts,
                    exc,
                )
                if attempt < self.attempts:
                    time.sleep(1.5 * attempt)
        raise ScrapeError(
            f"Could not fetch live BSE data after {self.attempts} attempts: {last_error}"
        ) from last_error

    # -- internals ------------------------------------------------------

    def _launch(self, playwright):
        """Prefer the system Chrome install, then Playwright's Chromium."""
        try:
            return playwright.chromium.launch(
                channel="chrome",
                headless=self.headless,
                args=CHROME_ARGS,
            )
        except PlaywrightError as exc:
            LOGGER.info("System Chrome unavailable (%s); trying bundled Chromium.", exc)
            return playwright.chromium.launch(
                headless=self.headless,
                args=CHROME_ARGS,
            )

    def _scrape_once(self) -> dict[str, Any]:
        with sync_playwright() as playwright:
            browser = self._launch(playwright)
            try:
                context = browser.new_context(
                    user_agent=USER_AGENT,
                    locale="en-IN",
                    timezone_id="Asia/Kolkata",
                    viewport={"width": 1440, "height": 1000},
                    extra_http_headers={
                        "Accept-Language": "en-IN,en;q=0.9",
                    },
                )
                context.add_init_script(STEALTH_SCRIPT)
                page = context.new_page()
                page.set_default_timeout(self.timeout_ms)

                # Keep a copy of BSE's own JSON response. The table is still
                # the primary source; this only fills gaps / acts as fallback.
                api_payload: dict[str, Any] = {}

                def capture(response) -> None:
                    if "MktRGainerLoserDataeqto" not in response.url:
                        return
                    try:
                        data = response.json()
                        if isinstance(data, dict):
                            api_payload.update(data)
                    except Exception:  # noqa: BLE001 - non-JSON responses
                        pass

                page.on("response", capture)

                LOGGER.info("Navigating to BSE gainers page")
                page.goto(
                    SOURCE_URL,
                    wait_until="domcontentloaded",
                    timeout=self.timeout_ms,
                )

                self._guard_against_block(page)
                self._wait_for_table(page)
                page.wait_for_timeout(700)  # let Angular finish the last paint

                table_html = page.evaluate(
                    """() => {
                        const tables = Array.from(document.querySelectorAll('table'));
                        const target = tables.find((table) => {
                            const text = table.innerText || '';
                            return /Security\\s*Code/i.test(text) && /LTP/i.test(text);
                        });
                        return target ? target.outerHTML : null;
                    }"""
                )
                if not table_html:
                    raise ScrapeError("Gainers table was not found in the rendered DOM.")

                rows = parse_gainers_table(table_html, api_payload)
                source = "dom"

                if not rows and api_payload:
                    rows = [
                        record
                        for record in (_row_from_api(item) for item in api_payload.get("Table", []))
                        if record["code"]
                    ]
                    rows.sort(
                        key=lambda item: (
                            item["pct_change"]
                            if item["pct_change"] is not None
                            else float("-inf")
                        ),
                        reverse=True,
                    )
                    source = "api-fallback"
                    LOGGER.warning("DOM parse empty; used BSE JSON response as fallback.")

                if not rows:
                    raise ScrapeError("BSE returned no gainers (empty table).")

                now = datetime.now(IST)
                LOGGER.info("Scraped %d gainers from BSE (%s)", len(rows), source)
                return {
                    "rows": rows,
                    "count": len(rows),
                    "fetched_at": now.isoformat(timespec="seconds"),
                    "source_url": SOURCE_URL,
                    "source": source,
                }
            finally:
                browser.close()

    def _guard_against_block(self, page) -> None:
        title = page.title() or ""
        body = page.inner_text("body")[:3000] if page.query_selector("body") else ""
        haystack = f"{title}\n{body}".lower()
        if "access denied" in haystack or "request rejected" in haystack:
            raise ScrapeError("BSE blocked the automated request (Access Denied).")

    def _wait_for_table(self, page) -> None:
        """Wait for Angular hydration, not just the initial HTML shell."""
        try:
            page.wait_for_selector(
                "table tbody tr",
                state="attached",
                timeout=45_000,
            )
            page.wait_for_function(
                """() => {
                    const rows = document.querySelectorAll('table tbody tr');
                    if (!rows.length) return false;
                    return Array.from(document.querySelectorAll('table')).some((table) => {
                        const text = table.innerText || '';
                        return /Security\\s*Code/i.test(text) && /LTP/i.test(text);
                    });
                }""",
                timeout=20_000,
            )
        except PlaywrightTimeoutError as exc:
            raise ScrapeError(
                "Timed out waiting for the BSE gainers table to hydrate."
            ) from exc


class GainersService:
    """Thread-safe, short-lived cache around the scraper.

    Scraping costs several seconds, so the API reuses a result for a few
    seconds and falls back to stale data if a live refresh fails.
    """

    def __init__(
        self,
        ttl_seconds: float = 20.0,
        min_force_interval: float = 3.0,
        scraper_factory=BseScraper,
    ) -> None:
        self.ttl_seconds = ttl_seconds
        self.min_force_interval = min_force_interval
        self._scraper_factory = scraper_factory
        self._lock = threading.Lock()
        self._payload: dict[str, Any] | None = None
        self._scraped_at: float = 0.0

    def get(self, force: bool = False) -> dict[str, Any]:
        with self._lock:
            age = (
                time.monotonic() - self._scraped_at
                if self._payload is not None
                else None
            )
            fresh = age is not None and age < self.ttl_seconds

            if self._payload is not None and not force and fresh:
                return self._envelope(cached=True, age=age)

            # Protect against refresh-spamming; serve cache for a moment.
            if (
                self._payload is not None
                and force
                and age is not None
                and age < self.min_force_interval
            ):
                return self._envelope(cached=True, age=age)

            try:
                payload = self._scraper_factory().scrape()
            except Exception as exc:  # noqa: BLE001 - surface as stale cache
                if self._payload is not None:
                    LOGGER.warning("Live refresh failed; serving cached data: %s", exc)
                    return self._envelope(
                        cached=True,
                        age=age or 0.0,
                        warning=(
                            "Live refresh failed, showing the last successful "
                            f"scrape. ({exc})"
                        ),
                    )
                raise

            self._payload = payload
            self._scraped_at = time.monotonic()
            return self._envelope(cached=False, age=0.0)

    def _envelope(
        self,
        *,
        cached: bool,
        age: float,
        warning: str | None = None,
    ) -> dict[str, Any]:
        assert self._payload is not None
        result = dict(self._payload)
        result["cached"] = cached
        result["age_seconds"] = round(age, 1)
        result["stale"] = bool(warning)
        if warning:
            result["warning"] = warning
        return result


def market_is_open(now: datetime | None = None) -> bool:
    """Regular BSE equity session: Mon-Fri, 09:15-15:30 IST."""
    now = now or datetime.now(IST)
    if now.weekday() >= 5:
        return False
    return dtime(9, 15) <= now.time() <= dtime(15, 30)


if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
    )
    result = BseScraper().scrape()
    print(json.dumps(result, indent=2, ensure_ascii=False))
