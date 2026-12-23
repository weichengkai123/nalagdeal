"""Public A-share information adapters, text normalization and SQLite storage."""
from __future__ import annotations

import hashlib
import html
import json
import os
import re
import sqlite3
import threading
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from html.parser import HTMLParser
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from urllib.request import Request, urlopen

DB_PATH = Path(os.environ.get("NEWS_DB_PATH", str(Path(__file__).parent / "data" / "news.sqlite3")))
FETCH_TIMEOUT = float(os.environ.get("NEWS_FETCH_TIMEOUT", "8"))
CACHE_SECONDS = int(os.environ.get("NEWS_CACHE_SECONDS", "300"))
CHINA_TZ = timezone(timedelta(hours=8))
QUERY_LOCKS = [threading.Lock() for _ in range(32)]
ALIASES = {"600519": "贵州茅台", "000001": "平安银行", "300750": "宁德时代", "601318": "中国平安"}


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@contextmanager
def database():
    connection = sqlite3.connect(DB_PATH, timeout=15)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    try:
        with connection:
            yield connection
    finally:
        connection.close()


def init_db() -> None:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.execute("PRAGMA journal_mode = WAL")
        # Keep the first version's table readable; add fields without dropping data.
        db.execute("""CREATE TABLE IF NOT EXISTS news_items (
            id INTEGER PRIMARY KEY, dedupe_hash TEXT NOT NULL UNIQUE,
            source TEXT NOT NULL, source_id TEXT, symbol TEXT,
            title TEXT NOT NULL, summary TEXT NOT NULL DEFAULT '',
            clean_text TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
            published_at TEXT, fetched_at TEXT NOT NULL)""")
        fields = {row[1] for row in db.execute("PRAGMA table_info(news_items)")}
        for name, definition in {
            "kind": "TEXT NOT NULL DEFAULT 'news'", "publisher": "TEXT NOT NULL DEFAULT ''",
            "raw_text": "TEXT NOT NULL DEFAULT ''", "origin_key": "TEXT",
        }.items():
            if name not in fields:
                db.execute(f"ALTER TABLE news_items ADD COLUMN {name} {definition}")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_news_origin ON news_items(origin_key)")
        db.execute("CREATE INDEX IF NOT EXISTS idx_news_date ON news_items(published_at DESC)")
        db.execute("""CREATE TABLE IF NOT EXISTS query_items (
            query TEXT NOT NULL, item_id INTEGER NOT NULL REFERENCES news_items(id),
            PRIMARY KEY(query, item_id))""")
        db.execute("""CREATE TABLE IF NOT EXISTS query_runs (
            query TEXT PRIMARY KEY, attempted_at TEXT NOT NULL,
            last_success_at TEXT, providers TEXT NOT NULL)""")


class PlainText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0

    def handle_starttag(self, tag, attrs):
        if tag in {"script", "style", "noscript"}:
            self.hidden += 1
        elif tag in {"br", "p", "div", "li", "tr", "hr"} and not self.hidden:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in {"script", "style", "noscript"}:
            self.hidden = max(0, self.hidden - 1)
        elif tag in {"p", "div", "li", "tr"} and not self.hidden:
            self.parts.append(" ")

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def clean_text(value: object) -> str:
    parser = PlainText()
    parser.feed(html.unescape(str(value or "")))
    parser.close()
    value = unicodedata.normalize("NFKC", "".join(parser.parts))
    value = re.sub(r"[\u200b-\u200f\ufeff]", "", value)
    value = re.sub(r"[\x00-\x1f\x7f]", " ", value)
    return re.sub(r"\s+", " ", value).strip()


def parse_news_time(value: object) -> str | None:
    try:
        if isinstance(value, (float, int)) or str(value).isdigit():
            timestamp = float(value)
            if timestamp > 10_000_000_000:
                timestamp /= 1000
            result = datetime.fromtimestamp(timestamp, timezone.utc)
        else:
            result = datetime.fromisoformat(str(value).replace("Z", "+00:00").replace("/", "-"))
            if result.tzinfo is None:
                result = result.replace(tzinfo=CHINA_TZ)
        return result.astimezone(timezone.utc).isoformat(timespec="seconds")
    except (ValueError, TypeError, OverflowError, OSError):
        return None


def safe_url(value: object) -> str:
    try:
        url = urlsplit(html.unescape(str(value or "")).strip())
        if url.scheme.lower() not in {"http", "https"} or not url.hostname or url.username or url.password:
            return ""
        params = [(k, v) for k, v in parse_qsl(url.query) if not k.lower().startswith("utm_")]
        return urlunsplit((url.scheme.lower(), url.netloc.lower(), url.path, urlencode(params), ""))
    except ValueError:
        return ""


def normalize_query(value: str) -> str:
    value = unicodedata.normalize("NFKC", value).strip()
    if not value or len(value) > 64 or re.search(r"[\x00-\x1f\x7f<>]", value):
        raise ValueError("请输入 1–64 个字符的股票代码或关键词。")
    match = re.fullmatch(r"(?:(?:SH|SZ|BJ))?(\d{6})(?:\.(?:SH|SZ|BJ))?", value.upper())
    return match[1] if match else re.sub(r"\s+", " ", value)


def stock_code(query: str) -> str:
    if re.fullmatch(r"\d{6}", query):
        return query
    return next((code for code, name in ALIASES.items() if name == query), "")


def fetch_json(url: str, jsonp: bool = False) -> dict:
    request = Request(url, headers={"User-Agent": "Mozilla/5.0 NOVA/1.0", "Accept": "application/json,text/plain,*/*", "Referer": "https://so.eastmoney.com/"})
    for attempt in range(2):
        try:
            with urlopen(request, timeout=FETCH_TIMEOUT) as response:
                raw = response.read(2_000_001)
                if len(raw) > 2_000_000:
                    raise ValueError("资讯响应过大")
                text = raw.decode(response.headers.get_content_charset() or "utf-8")
            if jsonp:
                match = re.fullmatch(r"\s*nova\((.*)\)\s*;?\s*", text, flags=re.S)
                if not match:
                    raise ValueError("资讯搜索响应格式变化")
                text = match[1]
            payload = json.loads(text)
            if not isinstance(payload, dict):
                raise ValueError("资讯响应不是对象")
            return payload
        except HTTPError as exc:
            if attempt or exc.code < 500:
                raise
        except (URLError, TimeoutError, ConnectionError):
            if attempt:
                raise
    raise ValueError("资讯请求失败")


def fetch_announcements(symbol: str) -> list[dict]:
    url = "https://np-anotice-stock.eastmoney.com/api/security/ann?" + urlencode({"sr": "-1", "page_size": 20, "page_index": 1, "ann_type": "A", "stock_list": symbol})
    payload = fetch_json(url)
    if payload.get("success") not in (None, 1, True) or not isinstance(payload.get("data"), dict) or not isinstance(payload["data"].get("list"), list):
        raise ValueError("公告接口响应格式变化")
    records = []
    for item in payload["data"]["list"]:
        article_id = item.get("art_code")
        if not article_id or not item.get("title"):
            continue
        # Some upstream endpoints may ignore an invalid stock filter.
        codes = [str(c.get("stock_code")) for c in item.get("codes", [])]
        if codes and symbol not in codes:
            continue
        categories = "、".join(clean_text(c.get("column_name")) for c in item.get("columns", []))
        records.append({"source": "东方财富公告", "source_id": str(article_id), "kind": "announcement", "symbol": symbol,
                        "publisher": "上市公司", "title": item["title"], "summary": categories,
                        "url": f"https://data.eastmoney.com/notices/detail/{symbol}/{article_id}.html",
                        "published_at": item.get("notice_date")})
    return records


def fetch_search(query: str) -> list[dict]:
    params = {"uid": "", "keyword": query, "type": ["cmsArticleWebOld"], "client": "web", "clientType": "web", "clientVersion": "curr",
              "param": {"cmsArticleWebOld": {"searchScope": "default", "sort": "default", "pageIndex": 1, "pageSize": 20, "preTag": "<em>", "postTag": "</em>"}}}
    url = "https://search-api-web.eastmoney.com/search/jsonp?" + urlencode({"cb": "nova", "param": json.dumps(params, ensure_ascii=False)})
    payload = fetch_json(url, jsonp=True)
    if payload.get("code") != 0 or not isinstance(payload.get("result"), dict) or not isinstance(payload["result"].get("cmsArticleWebOld"), list):
        raise ValueError("新闻搜索接口响应格式变化")
    return [{"source": "东方财富资讯", "source_id": str(item.get("code") or ""), "kind": "news", "title": item.get("title"),
             "summary": item.get("content"), "publisher": item.get("mediaName"), "url": item.get("url"), "published_at": item.get("date")}
            for item in payload["result"]["cmsArticleWebOld"]]


def fetch_sina(query: str) -> list[dict]:
    payload = fetch_json("https://feed.mix.sina.com.cn/api/roll/get?" + urlencode({"pageid": 153, "lid": 2509, "num": 50, "page": 1}))
    result = payload.get("result")
    if not isinstance(result, dict) or not isinstance(result.get("data"), list):
        raise ValueError("新浪滚动资讯响应格式变化")
    records = []
    for item in result["data"]:
        summary = item.get("intro") or item.get("summary") or ""
        if query.casefold() not in clean_text(f"{item.get('title', '')} {summary}").casefold():
            continue
        records.append({"source": "新浪财经", "source_id": str(item.get("oid") or item.get("id") or ""), "kind": "news", "title": item.get("title"),
                        "summary": summary, "publisher": item.get("media_name"), "url": item.get("url") or item.get("wapurl"), "published_at": item.get("ctime")})
    return records


def save_news(query: str, records: list[dict]) -> int:
    inserted = 0
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        for record in records:
            title = clean_text(record.get("title"))
            url = safe_url(record.get("url"))
            if not title or not url:
                continue
            source, source_id = clean_text(record.get("source")), clean_text(record.get("source_id"))
            summary = clean_text(record.get("summary"))
            published = parse_news_time(record.get("published_at"))
            date = datetime.fromisoformat(published).astimezone(CHINA_TZ).date().isoformat() if published else ""
            # Ignore highlighting/spacing differences while retaining punctuation.
            normalized_title = re.sub(r"\s+", "", title).casefold()
            fingerprint = hashlib.sha256(f"{normalized_title}|{date}".encode()).hexdigest()
            origin = f"{source}|{source_id}" if source_id else url.replace("http://", "https://", 1)
            row = db.execute("SELECT id FROM news_items WHERE origin_key = ? OR dedupe_hash = ?", (origin, fingerprint)).fetchone()
            if row:
                item_id = row["id"]
            else:
                cursor = db.execute("""INSERT INTO news_items
                    (dedupe_hash, source, source_id, symbol, title, summary, clean_text, url, published_at, fetched_at, kind, publisher, raw_text, origin_key)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                    (fingerprint, source, source_id, record.get("symbol", ""), title, summary, f"{title} {summary}".strip(), url, published, now_iso(),
                     record.get("kind", "news"), clean_text(record.get("publisher")), str(record.get("title") or "") + "\n" + str(record.get("summary") or ""), origin))
                item_id = cursor.lastrowid
                inserted += 1
            db.execute("INSERT OR IGNORE INTO query_items(query, item_id) VALUES (?, ?)", (query.casefold(), item_id))
    return inserted


def get_news(query: str, limit: int = 20, kind: str = "all", sort: str = "latest", refresh: bool = False, company_name: str = "") -> dict:
    query = normalize_query(query)
    if kind not in {"all", "news", "announcement"} or sort not in {"latest", "relevance"}:
        raise ValueError("不支持的资讯类型或排序方式。")
    if not 1 <= limit <= 50:
        raise ValueError("limit 必须在 1–50 之间。")
    key = query.casefold() if not company_name or company_name == ALIASES.get(query) else query.casefold() + "|" + company_name
    inserted = 0
    with QUERY_LOCKS[int(hashlib.sha256(key.encode()).hexdigest(), 16) % len(QUERY_LOCKS)]:
        with database() as db:
            run = db.execute("SELECT * FROM query_runs WHERE query = ?", (key,)).fetchone()
        old_providers = json.loads(run["providers"]) if run else []
        ttl = CACHE_SECONDS if old_providers and all(p["ok"] for p in old_providers) else min(60, CACHE_SECONDS)
        age = (datetime.now(timezone.utc) - datetime.fromisoformat(run["attempted_at"])).total_seconds() if run else float("inf")
        # An explicit refresh bypasses the normal TTL; concurrent requests share
        # the per-query lock and subsequent page loads use the newly saved cache.
        cached = bool(run and not refresh and age < ttl)
        if not cached:
            symbol = stock_code(query)
            search_term = company_name or ALIASES.get(symbol, query)
            jobs = [("东方财富资讯", fetch_search, search_term), ("新浪财经", fetch_sina, search_term)]
            if symbol:
                jobs.append(("东方财富公告", fetch_announcements, symbol))
            records, providers = [], []
            with ThreadPoolExecutor(max_workers=3) as pool:
                pending = [(name, term, pool.submit(fetcher, term)) for name, fetcher, term in jobs]
                for name, term, future in pending:
                    try:
                        fetched = future.result()
                        # The public search endpoint may return broad, weakly
                        # ranked matches; keep only rows that actually mention
                        # the requested company/keyword in clean text.
                        if name in {"东方财富资讯", "新浪财经"}:
                            needle = clean_text(term).casefold()
                            fetched = [record for record in fetched if needle in clean_text(f"{record.get('title', '')} {record.get('summary', '')}").casefold()]
                        records.extend(fetched)
                        providers.append({"name": name, "ok": True, "count": len(fetched)})
                    except (OSError, ValueError, KeyError, TypeError) as exc:
                        message = f"HTTP {exc.code}" if isinstance(exc, HTTPError) else "连接失败或响应格式变化"
                        providers.append({"name": name, "ok": False, "count": 0, "error": message})
            inserted = save_news(key, records)
            attempted = now_iso()
            last_success = attempted if any(p["ok"] for p in providers) else (run["last_success_at"] if run else None)
            with database() as db:
                db.execute("INSERT OR REPLACE INTO query_runs VALUES (?, ?, ?, ?)", (key, attempted, last_success, json.dumps(providers, ensure_ascii=False)))
        else:
            providers, attempted, last_success = old_providers, run["attempted_at"], run["last_success_at"]
        where = "FROM news_items n JOIN query_items q ON n.id = q.item_id WHERE q.query = ?"
        args = [key]
        if kind != "all":
            where += " AND n.kind = ?"
            args.append(kind)
        terms = list(dict.fromkeys([query.casefold(), ALIASES.get(stock_code(query), query).casefold()]))
        score = " + ".join("(CASE WHEN INSTR(LOWER(n.title), ?) > 0 THEN 3 ELSE 0 END + CASE WHEN INSTR(LOWER(n.summary), ?) > 0 THEN 1 ELSE 0 END)" for _ in terms)
        score_args = [term for term in terms for _ in range(2)]
        order = "relevance DESC, " if sort == "relevance" else ""
        with database() as db:
            total = db.execute("SELECT COUNT(*) " + where, args).fetchone()[0]
            rows = db.execute(f"SELECT n.*, ({score}) AS relevance {where} ORDER BY {order}n.published_at DESC, n.id DESC LIMIT ?", score_args + args + [limit]).fetchall()
            stored_total = db.execute("SELECT COUNT(*) FROM news_items").fetchone()[0]
        items = [{k: row[k] for k in row.keys() if k not in {"raw_text", "origin_key", "dedupe_hash"}} for row in rows]
        return {"query": query, "items": items, "total": total, "stored_total": stored_total, "inserted": inserted,
                "cached": cached, "degraded": any(not p["ok"] for p in providers), "unavailable": all(not p["ok"] for p in providers),
                "providers": providers, "last_attempt_at": attempted, "last_success_at": last_success, "real": True, "sort": sort, "kind": kind}
