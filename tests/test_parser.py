"""Unit tests for the pure DOM-parsing part of the scraper (no browser needed)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scraper import parse_gainers_table  # noqa: E402

TABLE_HTML = """
<table class="table">
  <thead>
    <tr>
      <th>Security Code</th>
      <th>Security Name</th>
      <th>Group</th>
      <th>LTP</th>
      <th>Chg</th>
      <th>% Chg</th>
    </tr>
  </thead>
  <tbody>
    <tr>
      <td>532641</td>
      <td title="Nandan Denim Ltd"><a href="/stock-share-price/nandan-denim-ltd/ndl/532641/">NDL</a></td>
      <td>B</td>
      <td>2.82</td>
      <td>0.47</td>
      <td>+20.00</td>
    </tr>
    <tr>
      <td>512597</td>
      <td title="Keynote Financial Services Ltd"><a href="/stock-share-price/keynote-financial-services-ltd/keyfinserv/512597/">KEYFINSERV</a></td>
      <td>B</td>
      <td>251.50</td>
      <td>41.90</td>
      <td>+19.99</td>
    </tr>
    <tr>
      <td>500000</td>
      <td title="Small Gain Ltd"><a href="/stock-share-price/small-gain-ltd/small/500000/">SMALL</a></td>
      <td>X</td>
      <td>1,234.50</td>
      <td>5.00</td>
      <td>+0.41</td>
    </tr>
  </tbody>
</table>
"""


class ParseGainersTableTests(unittest.TestCase):
    def test_extracts_and_sorts_rows(self):
        rows = parse_gainers_table(TABLE_HTML)
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[0]["code"], "532641")
        self.assertEqual(rows[0]["symbol"], "NDL")
        self.assertEqual(rows[0]["name"], "Nandan Denim Ltd")
        self.assertEqual(rows[0]["ltp"], 2.82)
        self.assertEqual(rows[0]["change"], 0.47)
        self.assertEqual(rows[0]["pct_change"], 20.0)
        self.assertEqual(
            rows[0]["url"],
            "https://www.bseindia.com/stock-share-price/nandan-denim-ltd/ndl/532641/",
        )
        self.assertEqual(rows[-1]["code"], "500000")
        self.assertEqual(rows[-1]["ltp"], 1234.50)

    def test_api_name_enrichment(self):
        html = TABLE_HTML.replace(' title="Nandan Denim Ltd"', "")
        api_payload = {
            "Table": [
                {"scrip_cd": 532641, "scripname": "NDL", "LONG_NAME": "Nandan Denim Ltd"}
            ]
        }
        rows = parse_gainers_table(html, api_payload)
        self.assertEqual(rows[0]["name"], "Nandan Denim Ltd")

    def test_rejects_unsafe_urls(self):
        html = TABLE_HTML.replace(
            "/stock-share-price/nandan-denim-ltd/ndl/532641/",
            "javascript:alert(1)",
        )
        rows = parse_gainers_table(html)
        self.assertEqual(rows[0]["url"], "")

    def test_ignores_incomplete_rows(self):
        html = TABLE_HTML.replace(
            "<td>512597</td>",
            "<td></td>",
        )
        rows = parse_gainers_table(html)
        self.assertEqual([row["code"] for row in rows], ["532641", "500000"])


if __name__ == "__main__":
    unittest.main()
