# BSE India — Live Top Gainers Scraper

A Python web app that scrapes the live **Top Gainers (Equity)** table from
[bseindia.com](https://www.bseindia.com/markets/equity/EQReports/mktwatchR.html?filter=gainer*all$all$)
and serves it through a Flask API and a clean, auto-refreshing HTML frontend.

No financial-data wrapper libraries are used. The data is extracted by driving
a real Chrome instance with Playwright, waiting for the Angular app to hydrate,
and traversing the rendered table DOM.

![stack](https://img.shields.io/badge/Python-3.10%2B-3776AB) ![stack](https://img.shields.io/badge/Flask-3.x-000000) ![stack](https://img.shields.io/badge/Playwright-Chrome-2EAD33)

---

## Features

- **Live BSE data** — Security Code, Company Name, LTP, Change and % Change.
- **Headless Chrome scraping** — handles BSE's Angular hydration and Akamai
  bot filtering that reject plain `requests` calls.
- **Resilient extraction** — explicit waits, block-page detection, 3 retries,
  dynamic column mapping, and a JSON fallback if the table layout changes.
- **Fast API** — 20-second server-side cache, stale-data fallback when a live
  refresh fails, and a force-refresh endpoint.
- **Polished frontend** — responsive table, client-side search, sortable
  columns, market-open indicator, auto-refresh countdown, skeleton loading and
  error/warning banners.
- **No data wrappers** — only Playwright + BeautifulSoup + Flask.

## Project structure

```
.
├── app.py               # Flask app, JSON API and page route
├── scraper.py           # Playwright + BeautifulSoup scraper, cache service, CLI
├── requirements.txt
├── templates/
│   └── index.html       # Frontend markup
├── static/
│   ├── style.css        # Responsive styling
│   └── app.js           # Fetching, rendering, search, sorting, auto-refresh
└── tests/
    ├── test_parser.py   # DOM parsing tests (fixtures, no browser)
    └── test_service.py  # Cache / stale-data tests
```

## Setup

```bash
cd "Bse Data Scraper"

python3 -m venv .venv
source .venv/bin/activate

pip install -r requirements.txt
```

The scraper prefers an already-installed Google Chrome. If Chrome is not
available, install Playwright's bundled Chromium:

```bash
python -m playwright install chromium
```

## Run

```bash
python app.py
```

Open **http://127.0.0.1:5000**.

The first page load may take a few seconds while Chrome renders BSE and the
table hydrates. After that, the API serves cached data and the frontend
auto-refreshes every 20 seconds.

Useful environment variables:

| Variable | Default | Description |
| --- | --- | --- |
| `HOST` | `127.0.0.1` | Bind address |
| `PORT` | `5000` | HTTP port |
| `BSE_WARM_CACHE` | `1` | Set to `0` to skip the startup warm-up scrape |

### Run the scraper from the CLI

```bash
python scraper.py
```

This prints the full JSON payload, which is handy for debugging without the web
server.

### Run the tests

```bash
python -m unittest discover -s tests -v
```

The tests cover header mapping, company-name extraction, URL sanitising, cache
reuse and stale-data fallback. They do not need a browser or network access.

## API

### `GET /api/gainers`

Returns the cached result, scraping only when the cache is older than 20 seconds.

```json
{
  "ok": true,
  "rows": [
    {
      "code": "532641",
      "symbol": "NDL",
      "name": "Nandan Denim Ltd",
      "group": "B",
      "ltp": 2.82,
      "change": 0.47,
      "pct_change": 20.0,
      "url": "https://www.bseindia.com/stock-share-price/nandan-denim-ltd/ndl/532641/"
    }
  ],
  "count": 50,
  "fetched_at": "2026-12-09T11:14:59+05:30",
  "source_url": "https://www.bseindia.com/...",
  "source": "dom",
  "cached": false,
  "age_seconds": 0.0,
  "stale": false,
  "market_open": true,
  "server_time": "2026-12-09T11:14:59+05:30"
}
```

- `GET /api/gainers?refresh=1` forces a fresh scrape (rate-limited to one every
  few seconds).
- `GET /health` returns a simple health check.

## How it works

1. **Navigate.** Playwright launches system Chrome with a realistic user agent,
   `en-IN` locale, Asia/Kolkata timezone and a small `navigator.webdriver`
   shim.
2. **Wait for hydration.** BSE is an Angular SPA, so the initial HTML contains
   no table. The scraper waits for `table tbody tr` *and* verifies that the
   table contains `Security Code` and `LTP` headers before reading anything.
3. **Detect blocks.** If the page title/body says `Access Denied` or
   `Request Rejected`, the attempt is treated as a failure and retried.
4. **Traverse the DOM.** The rendered table HTML is parsed with BeautifulSoup.
   Column indexes are mapped from the actual header text (not hard-coded), and
   the full company name is read from each name cell's `title` attribute.
5. **Normalise.** Prices, changes and percentages are stripped of commas and
   `+` signs, rows are de-duplicated by security code and sorted by % change.
6. **Cache.** A thread-safe service caches the result for 20 seconds. If a live
   refresh fails, the last successful payload is returned with `stale: true`
   and a warning instead of an error.

### Why not just call BSE's JSON API?

The internal endpoint (`MktRGainerLoserDataeqto`) exists, but direct requests
from `curl`/`requests` are rejected by Akamai's edge. The Playwright browser
session passes the checks, so the DOM is the primary source. The JSON response
observed by that same browser is captured only as a fallback/enrichment source
— the table traversal remains the main extraction path.

## Configuration

Scraper tuning lives in `scraper.py`:

- `BseScraper(timeout_ms=..., attempts=...)` — page timeout and retry count.
- `GainersService(ttl_seconds=20)` — cache lifetime.
- `SOURCE_URL` — target BSE market-watch URL.

Frontend refresh interval: `REFRESH_SECONDS` in `static/app.js`.

## Troubleshooting

| Symptom | Fix |
| --- | --- |
| `Executable doesn't exist` from Playwright | `python -m playwright install chromium`, or install Google Chrome |
| `BSE blocked the automated request` | Wait a minute and retry; BSE occasionally tightens rate limits. The app keeps serving the last good cache. |
| Empty table | BSE may have changed its table layout. Run `python scraper.py` to inspect the payload/logs. |
| Port already in use | `PORT=5055 python app.py` |

## Notes

- This project is for educational and informational purposes. BSE data is
  provided as-is and is not intended for trading decisions.
- The market-open indicator only checks regular session hours
  (Mon–Fri, 09:15–15:30 IST); exchange holidays are not modelled.
- Please scrape responsibly. The 20-second cache exists to avoid hammering BSE.
