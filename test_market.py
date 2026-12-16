"""Repeatable offline checks for the quote API, indicators and source fallbacks."""
import json
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest.mock import patch

import market


def sample(n=25):
    rows = []
    for i in range(1, n + 1):
        day = (date(2026, 1, 1) + timedelta(days=i)).isoformat()
        rows.append([day, i, i, i + 0.5, i - 0.5, 100, 10000 * i, 1])
    return market.normalize(rows, "day")


class MarketTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        cache = patch.object(market, "CACHE", Path(folder.name) / "test.db")
        cache.start()
        self.addCleanup(cache.stop)
        offline = patch.object(market, "fetch_json", side_effect=OSError("offline"))
        self.fetch = offline.start()
        self.addCleanup(offline.stop)

    def respond(self, payload):
        self.fetch.side_effect = None
        self.fetch.return_value = payload

    def test_exchanges_and_invalid_requests(self):
        self.assertEqual(market.security("sh600519"), "sh600519")
        self.assertEqual(market.security("000001.SZ"), "sz000001")
        self.assertEqual(market.security("920001"), "bj920001")
        for symbol in ["sz600519", "000001.SH", "XYZ", "../600519", "999999", "SH600519.SZ"]:
            with self.assertRaises(ValueError):
                market.quote_for(symbol)
        with self.assertRaises(ValueError):
            market.quote_for("600519", "tick")
        with self.assertRaises(ValueError):
            market.market_overview(["600519"] * 11)
        self.fetch.assert_not_called()

    def test_normalize_orders_validates_and_deduplicates(self):
        rows = [
            ["202612091001", "10", "11", "11.2", "9.7", "110"],
            ["202612091000", "9", "10", "10", "9", "80"],
            ["202612091001", "10", "11", "11.2", "9.7", "112"],
            ["202612091002", "10", "11", "8", "10", "1"],
            ["202612091003", "10", "11", "12", "10", "NaN"],
            ["bad date", "10", "11", "12", "10", "9"],
        ]
        bars = market.normalize(rows, "5m")
        self.assertEqual([b["time"] for b in bars], ["2026-12-09 10:00", "2026-12-09 10:01"])
        self.assertEqual(bars[-1]["volume"], 112)
        self.assertEqual([bars[-1][k] for k in ("open", "close", "low", "high")], [10, 11, 9.7, 11.2])

    def test_ma_macd_bollinger_and_warmup(self):
        bars = sample()
        market.indicators(bars)
        self.assertIsNone(bars[3]["ma5"])
        self.assertEqual(bars[4]["ma5"], 3)
        self.assertEqual(bars[9]["ma10"], 5.5)
        self.assertIsNone(bars[18]["boll_upper"])
        self.assertEqual(bars[19]["ma20"], 10.5)
        self.assertAlmostEqual(bars[19]["boll_upper"], 10.5 + 2 * 33.25 ** .5, places=4)
        self.assertAlmostEqual(bars[19]["boll_lower"], 10.5 - 2 * 33.25 ** .5, places=4)
        self.assertEqual(bars[0]["macd"], 0)
        dif = 2 / 13 - 2 / 27
        self.assertAlmostEqual(bars[1]["dif"], dif, places=5)
        self.assertAlmostEqual(bars[1]["dea"], dif / 5, places=5)
        self.assertAlmostEqual(bars[1]["macd"], 2 * (dif - dif / 5), places=5)
        json.dumps(bars, allow_nan=False)

    def test_spike_excludes_current_bar_and_handles_zero(self):
        bars = sample(7)
        bars[5]["volume"] = 200
        bars[6]["volume"] = 239.99
        market.indicators(bars)
        self.assertIsNone(bars[4]["volume_ratio"])
        self.assertEqual(bars[5]["volume_ratio"], 2)
        self.assertTrue(bars[5]["spike"])
        self.assertFalse(bars[6]["spike"])
        for bar in bars[:5]:
            bar["volume"] = 0
        market.indicators(bars)
        self.assertFalse(bars[5]["spike"])
        self.assertIsNone(bars[5]["volume_ratio"])

    def test_eastmoney_minute_session_summary_and_limits(self):
        self.fetch.side_effect = [
            OSError("primary unavailable"),
            {"data": {"code": "000001", "name": "平安银行", "klines": [
                "2026-12-14 15:00,12,12,12,12,1100,1320000,0,0,0,0",
                "2026-12-15 09:31,10,10.5,10.7,9.9,400,420000,8,5,0.5,0",
                "2026-12-15 09:32,10.5,11,11,10.4,100,110000,6,4.76,0.5,0",
            ]}},
            {"data": {"f57": "000001", "f51": 11, "f52": 9, "f86": 1797313297}},
        ]
        with self.assertLogs(level="WARNING"):
            q = market.quote_for("000001", "1m")
        self.assertEqual(q["limit"], "涨停")
        self.assertEqual(q["previous"], 10)
        self.assertEqual(q["change_percent"], 10)
        self.assertEqual(q["volume"], 500)
        self.assertEqual(q["amount"], 530000)
        self.assertEqual([q[k] for k in ("open", "high", "low", "price")], [10, 11, 9.9, 11])
        self.assertEqual(len(q["bars"]), 2)

    def test_tencent_cache_refresh_and_outage(self):
        qt = [""] * 49
        qt[1:5] = ["贵州茅台", "600519", "99", "110"]
        qt[30], qt[37], qt[48] = "20261215150000", "12.4", "99"
        self.fetch.side_effect = [{"data": {"sh600519": {
            "qt": {"sh600519": qt}, "day": [["2026-12-15", 110, 99, 110, 99, 100]]}}}]
        q = market.quote_for("600519")
        self.assertFalse(q["mock"])
        self.assertEqual(q["source"], "腾讯证券")
        self.assertEqual(q["limit"], "跌停")
        self.assertEqual(q["amount"], 124000)
        self.assertTrue(market.quote_for("600519")["cached"])
        self.assertEqual(self.fetch.call_count, 1)
        self.fetch.side_effect = OSError("offline")
        with self.assertLogs(level="WARNING"):
            old = market.quote_for("600519", refresh=True)
            self.assertTrue(old["stale"])
            self.assertEqual(q["bars"], old["bars"])
            with self.assertRaises(market.MarketError):
                market.quote_for("600519", "5m")
            with self.assertRaises(market.MarketError):
                market.quote_for("300750")
        self.assertEqual(old["fetched_at"], q["fetched_at"])

    def test_benchmark_joins_common_dates_only(self):
        bars = sample(5)
        stock = dict(bars=bars, symbol="600519", name="贵州茅台", stale=False)
        index = dict(bars=[dict(bars[i], close=10 + i) for i in (1, 3, 4)], stale=True)
        with patch.object(market, "snapshot", side_effect=[stock, index]):
            res = market.compare("600519", 20)
        self.assertTrue(res["stale"])
        self.assertEqual(len(res["points"]), 3)
        self.assertEqual(res["points"][0]["stock"], 0)
        self.assertEqual(res["points"][-1]["stock"], 150)
        self.assertEqual(res["points"][-1]["index"], 27.27)

    def test_flow_and_exact_name(self):
        self.respond({"data": {"code": "600900", "name": "长江电力", "klines": [
            "2026-10-16,30000,10", "2026-10-14,-10000,20", "2026-10-15,-,10"]}})
        flow = market.fund_flow("600900")
        self.assertEqual(flow["total"], 20000)
        self.assertEqual(flow["points"][-1]["date"], "2026-10-16")
        self.respond({"QuotationCodeTable": {"Data": [
            {"Name": "长江电力", "Code": "CYPC", "Classify": "LSEIOB"},
            {"Name": "长江电力", "Code": "600900", "Classify": "AStock"}]}})
        self.assertEqual(market.resolve_name("长江电力"), "600900")
        self.assertIsNone(market.resolve_name("电力"))


if __name__ == "__main__":
    unittest.main()
