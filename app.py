"""Small, dependency-free web app: static frontend + JSON market API."""

from __future__ import annotations

import json
import math
import os
import re
import sqlite3
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import news


ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"
PORT = int(os.environ.get("PORT", "8000"))

COMPANIES = {
    "600519": ("贵州茅台", "白酒", 1488.00, 8.42),
    "000001": ("平安银行", "银行", 11.42, -0.18),
    "300750": ("宁德时代", "电池", 258.31, 3.16),
    "601318": ("中国平安", "保险", 52.67, 0.74),
    "AAPL": ("Apple Inc.", "Technology", 237.49, 1.82),
    "NVDA": ("NVIDIA Corporation", "Semiconductors", 141.23, 3.67),
    "MSFT": ("Microsoft Corporation", "Technology", 412.28, -1.34),
    "TSLA": ("Tesla, Inc.", "Automotive", 345.81, 8.42),
    "AMZN": ("Amazon.com, Inc.", "Consumer cyclical", 221.42, 2.18),
    "GOOGL": ("Alphabet Inc.", "Communication services", 176.14, 0.92),
    "META": ("Meta Platforms, Inc.", "Communication services", 603.35, -2.46),
    "BABA": ("Alibaba Group Holding", "Consumer cyclical", 118.73, 1.29),
    "NFLX": ("Netflix, Inc.", "Communication services", 936.45, 5.12),
    "AMD": ("Advanced Micro Devices", "Semiconductors", 164.87, -0.74),
}

MARKET = [
    {"symbol": "SPX", "name": "S&P 500", "value": "5,842.47", "change": "+0.82%", "positive": True},
    {"symbol": "NDX", "name": "NASDAQ 100", "value": "20,324.46", "change": "+1.14%", "positive": True},
    {"symbol": "DJI", "name": "DOW JONES", "value": "43,828.06", "change": "−0.18%", "positive": False},
]


news.init_db()


def quote_for(symbol: str) -> dict:
    symbol = symbol.upper()
    if not re.fullmatch(r"[A-Z0-9.^-]{1,12}", symbol):
        raise ValueError("Use a stock code or ticker with 1–12 letters or numbers.")
    is_a_share = bool(re.fullmatch(r"\d{6}", symbol))
    name, sector, price, change = COMPANIES.get(symbol, (f"{symbol} A股", "Market data · Mock", 42.50, 0.83))
    if symbol not in COMPANIES:
        seed = sum((i + 1) * ord(char) for i, char in enumerate(symbol))
        price = round(18 + seed % 460 + (seed % 97) / 100, 2)
        change = round(((seed % 170) - 65) / 100, 2)

    # Stable sample history so that the same symbol paints the same chart on each visit.
    seed = sum((i + 7) * ord(char) for i, char in enumerate(symbol))
    points = []
    for i in range(48):
        wave = math.sin(i * 0.34 + seed) * 0.012 + math.sin(i * 0.11 + seed / 3) * 0.019
        drift = (i / 47 - 0.5) * (change / 100) * 0.55
        points.append(round(price * (1 + wave + drift), 2))
    points[-1] = price
    previous = price - change
    return {
        "symbol": symbol,
        "name": name,
        "sector": sector,
        "price": price,
        "change": change,
        "change_percent": round(change / previous * 100, 2),
        "currency": "CNY" if is_a_share else "USD",
        "exchange": ("SSE" if symbol.startswith(("5", "6", "688", "689")) else "SZSE") if is_a_share else "NASDAQ",
        "market_cap": "¥2.14T" if is_a_share else ("$3.58T" if symbol == "AAPL" else "$1.24T"),
        "volume": "12.86M" if is_a_share else "48.26M",
        "avg_volume": "15.14M" if is_a_share else "53.14M",
        "day_range": [round(price * 0.984, 2), round(price * 1.021, 2)],
        "week_range": [round(price * 0.67, 2), round(price * 1.18, 2)],
        "series": points,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "mock": True,
    }


class AppHandler(BaseHTTPRequestHandler):
    server_version = "NOVA/1.0"

    def log_message(self, fmt: str, *args) -> None:
        # Keep the local console readable while still showing requests.
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    def send_bytes(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def send_json(self, payload: dict, status: int = 200) -> None:
        self.send_bytes(json.dumps(payload, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8", status)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            self.send_json({"ok": True, "service": "nova-market-api", "mode": "mock-quotes-live-news", "news_source": "东方财富新闻与公告 + 新浪财经", "storage": "sqlite"})
            return
        if parsed.path == "/api/market":
            self.send_json({"indices": MARKET, "updated_at": datetime.now(timezone.utc).isoformat(), "mock": True})
            return
        if parsed.path == "/api/quote":
            symbol = parse_qs(parsed.query).get("symbol", [""])[0].strip()
            if not symbol:
                self.send_json({"error": "Enter a stock ticker, for example AAPL."}, 400)
                return
            try:
                self.send_json(quote_for(symbol))
            except ValueError as exc:
                self.send_json({"error": str(exc)}, 400)
            return
        if parsed.path == "/api/news":
            params = parse_qs(parsed.query)
            query = params.get("q", params.get("query", [""]))[0]
            try:
                limit = int(params.get("limit", ["20"])[0])
                payload = news.get_news(query, limit, kind=params.get("kind", ["all"])[0],
                                        sort=params.get("sort", ["latest"])[0],
                                        refresh=params.get("refresh", ["0"])[0] == "1")
                self.send_json(payload)
            except ValueError as exc:
                self.send_json({"error": str(exc)}, 400)
            except sqlite3.Error:
                self.send_json({"error": "资讯数据库暂不可用，请稍后重试。"}, 503)
            return

        # The UI is kept in its own folder; this server only delivers the built-in static assets.
        requested = "index.html" if parsed.path == "/" else parsed.path.lstrip("/")
        file_path = (FRONTEND / requested).resolve()
        if not file_path.is_relative_to(FRONTEND.resolve()) or not file_path.is_file():
            self.send_json({"error": "Not found"}, 404)
            return
        content_types = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".svg": "image/svg+xml"}
        self.send_bytes(file_path.read_bytes(), content_types.get(file_path.suffix, "application/octet-stream"))


if __name__ == "__main__":
    server = ThreadingHTTPServer(("0.0.0.0", PORT), AppHandler)
    print(f"NOVA Market Terminal running at http://localhost:{PORT}")
    print("API health: http://localhost:{}/api/health".format(PORT))
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServer stopped.")
    finally:
        server.server_close()
