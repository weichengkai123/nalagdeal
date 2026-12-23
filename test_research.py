import unittest
from datetime import datetime
import research
import market


class ResearchTests(unittest.TestCase):
    def test_event_windows(self):
        times = ["2026-12-11T00:59:00+00:00", "2026-12-11T02:00:00+00:00",
                 "2026-12-12T02:00:00+00:00", "2026-12-14T02:00:00+00:00"]
        rows = [dict(kind="news", title="公司拟增持", summary="", published_at=t, url="", source="测试") for t in times]
        rows.append(dict(rows[0], kind="announcement"))
        bars = [dict(time=t, pct=3, volume_ratio=1, macd=0, ma5=10, close=10, spike=False)
                for t in ["2026-12-10", "2026-12-11", "2026-12-14", "2026-12-15"]]
        q = dict(name="公司", symbol="600519", bars=bars, stale=True, fetched_at="2026-12-15T14:00:00+08:00")
        d = research.analyze(q, dict(items=rows, degraded=False, unavailable=False),
                             datetime(2026,12,16,16,tzinfo=market.CHINA))
        self.assertEqual([e["response"] and e["response"]["date"] for e in d["events"]],
                         ["2026-12-11","2026-12-14","2026-12-14",None,"2026-12-14"])
        self.assertIn("2 个不同交易日", d["report"])

    def test_negation(self):
        tags, score = research.extract(dict(title="公司未发生债务违约，净利润同比增长", summary=""), "公司", "600519")
        self.assertEqual(len(tags), 1)
        self.assertEqual(score, 1)
