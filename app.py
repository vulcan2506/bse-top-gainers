"""Flask frontend + JSON API for the live BSE Top Gainers scraper."""

from __future__ import annotations

import logging
import os
import threading
from datetime import datetime

from flask import Flask, jsonify, render_template, request

from scraper import IST, SOURCE_URL, BseScraper, GainersService, market_is_open

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)-7s %(name)s: %(message)s",
)

app = Flask(__name__)
app.config["JSON_SORT_KEYS"] = False

service = GainersService(ttl_seconds=20.0)


@app.get("/")
def index():
    return render_template("index.html", source_url=SOURCE_URL)


@app.get("/api/gainers")
def api_gainers():
    force = request.args.get("refresh", "").lower() in {"1", "true", "yes"}
    try:
        payload = service.get(force=force)
    except Exception as exc:  # noqa: BLE001 - return a clean API error
        app.logger.exception("Failed to scrape BSE gainers")
        return (
            jsonify(
                {
                    "ok": False,
                    "error": (
                        "Could not fetch live data from BSE. The site may be "
                        "blocking automated requests or the table layout changed."
                    ),
                    "detail": str(exc),
                }
            ),
            502,
        )

    now = datetime.now(IST)
    response = jsonify(
        {
            "ok": True,
            **payload,
            "market_open": market_is_open(now),
            "server_time": now.isoformat(timespec="seconds"),
        }
    )
    response.headers["Cache-Control"] = "no-store, max-age=0"
    return response


@app.get("/health")
def health():
    return jsonify({"ok": True, "service": "bse-top-gainers"})


def _warm_cache() -> None:
    try:
        service.get()
    except Exception as exc:  # noqa: BLE001 - warm-up is best-effort
        app.logger.warning("Cache warm-up failed: %s", exc)


if __name__ == "__main__":
    if os.environ.get("BSE_WARM_CACHE", "1") != "0":
        threading.Thread(target=_warm_cache, daemon=True, name="bse-warmup").start()

    app.run(
        host=os.environ.get("HOST", "127.0.0.1"),
        port=int(os.environ.get("PORT", "5000")),
        debug=False,
        use_reloader=False,
    )
