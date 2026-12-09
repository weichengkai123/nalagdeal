"""Offline tests for the news ingestion and storage pipeline."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import news


class NewsPipelineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.db_path_patch = patch.object(news, "DB_PATH", Path(self.temp.name) / "news.sqlite3")
        self.db_path_patch.start()
        news.init_db()
        self.search = patch.object(news, "fetch_search")
        self.sina = patch.object(news, "fetch_sina")
        self.announcements = patch.object(news, "fetch_announcements")
        self.mock_search = self.search.start()
        self.mock_sina = self.sina.start()
        self.mock_announcements = self.announcements.start()
        self.mock_search.return_value = []
        self.mock_sina.return_value = []
        self.mock_announcements.return_value = []

    def tearDown(self):
        patch.stopall()
        self.temp.cleanup()

    def test_cleaning_and_timestamp_normalization(self):
        self.assertEqual(news.clean_text("<p>Market&nbsp;update</p><script>ignored()</script>"), "Market update")
        self.assertEqual(news.parse_news_time("2026-12-09 09:30:00"), "2026-12-09T01:30:00+00:00")

    def test_code_aliases_and_search_validation(self):
        self.assertEqual(news.normalize_query("sh600519"), "600519")
        self.assertEqual(news.stock_code("贵州茅台"), "600519")
        with self.assertRaises(ValueError):
            news.normalize_query("<script>")

    def test_cross_source_deduplication_and_cache(self):
        first = {"source": "东方财富资讯", "source_id": "a1", "kind": "news", "title": "贵州茅台企业经营更新", "summary": "<b>摘要</b>", "publisher": "财经媒体", "url": "https://finance.example/a", "published_at": "2026-12-09 09:30:00"}
        duplicate = {**first, "source": "新浪财经", "source_id": "b1", "url": "https://finance.example/b"}
        filing = {"source": "东方财富公告", "source_id": "c1", "kind": "announcement", "title": "年度报告", "summary": "定期报告", "publisher": "上市公司", "url": "https://exchange.example/c", "published_at": "2026-12-08 18:00:00"}
        self.mock_search.return_value = [first]
        self.mock_sina.return_value = [duplicate]
        self.mock_announcements.return_value = [filing]

        result = news.get_news("600519")
        self.assertEqual(result["total"], 2)
        self.assertEqual(result["inserted"], 2)
        self.assertEqual(result["stored_total"], 2)
        self.assertEqual(sum(item["kind"] == "news" for item in result["items"]), 1)
        self.assertNotIn("<b>", result["items"][0]["summary"])
        self.assertTrue(news.get_news("600519")["cached"])
        self.mock_announcements.assert_called_once_with("600519")

    def test_type_filter_and_relevance_sort(self):
        self.mock_search.return_value = [
            {"source": "资讯", "source_id": "a", "kind": "news", "title": "贵州茅台最新消息", "summary": "市场关注", "url": "https://example.test/a", "published_at": "2026-12-08 18:00:00"},
            {"source": "资讯", "source_id": "b", "kind": "news", "title": "行业新闻", "summary": "贵州茅台相关企业", "url": "https://example.test/b", "published_at": "2026-12-09 09:00:00"},
            {"source": "公告", "source_id": "c", "kind": "announcement", "title": "贵州茅台公司公告", "summary": "年度报告", "url": "https://example.test/c", "published_at": "2026-12-09 08:00:00"},
        ]
        news.get_news("贵州茅台")
        ranked = news.get_news("贵州茅台", kind="news", sort="relevance")
        self.assertEqual(ranked["total"], 2)
        self.assertEqual(ranked["items"][0]["title"], "贵州茅台最新消息")
        filings = news.get_news("贵州茅台", kind="announcement")
        self.assertEqual([item["title"] for item in filings["items"]], ["贵州茅台公司公告"])

    def test_invalid_urls_are_not_stored(self):
        self.mock_search.return_value = [{"source": "资讯", "source_id": "x", "title": "安全检查不安全链接", "url": "javascript:alert(1)"}]
        result = news.get_news("安全检查")
        self.assertEqual(result["total"], 0)
        self.assertEqual(result["inserted"], 0)

    def test_manual_refresh_bypasses_cache(self):
        self.mock_search.return_value = [{"source": "资讯", "source_id": "x", "kind": "news", "title": "Refresh check", "url": "https://example.test/x"}]
        news.get_news("Refresh check")
        result = news.get_news("Refresh check", refresh=True)
        self.assertFalse(result["cached"])
        self.assertEqual(self.mock_search.call_count, 2)


if __name__ == "__main__":
    unittest.main()
