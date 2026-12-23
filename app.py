"""Small, dependency-free web app: static frontend + JSON market API."""

from __future__ import annotations

import json
import os
import sqlite3
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import research
import market
import news


ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT / "frontend"
PORT = int(os.environ.get("PORT", "8000"))

news.init_db()


class AppHandler(BaseHTTPRequestHandler):
    server_version = "NOVA/3.0"

    def log_message(self, fmt: str, *args) -> None:
        # Keep the local console readable while still showing requests.
        print(f"[{self.log_date_time_string()}] {fmt % args}")

    def send_bytes(self, body: bytes, content_type: str, status: int = 200) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "public, max-age=86400" if self.path.startswith("/vendor/") else "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        try:
            self.wfile.write(body)
        except (ConnectionResetError, BrokenPipeError, ConnectionAbortedError):
            pass  # A newer stock or period was selected.

    def send_json(self, payload: dict, status: int = 200) -> None:
        self.send_bytes(json.dumps(payload, ensure_ascii=False, allow_nan=False).encode("utf-8"), "application/json; charset=utf-8", status)

    def do_GET(self) -> None:  # noqa: N802
        parsed = urlparse(self.path)
        if parsed.path == "/api/health":
            self.send_json({"ok": True, "service": "nova-market-api", "mode": "live-quotes-live-news",
                            "market_sources": ["东方财富", "腾讯证券"], "periods": list(market.PERIODS),
                            "news_source": "东方财富新闻与公告 + 新浪财经", "storage": "sqlite"})
            return
        if parsed.path in {"/api/market", "/api/quote", "/api/compare", "/api/flow", "/api/resolve", "/api/research"}:
            params = parse_qs(parsed.query)
            symbol = params.get("symbol", [""])[0].strip()
            refresh = params.get("refresh", ["0"])[0] == "1"
            try:
                if parsed.path == "/api/market":
                    symbols = [s for s in params.get("symbols", [""])[0].split(",") if s]
                    payload = market.market_overview(symbols, refresh)
                elif parsed.path == "/api/research":
                    payload = research.research(symbol)
                elif parsed.path == "/api/resolve":
                    name = news.normalize_query(params.get("q", [""])[0])
                    payload = {"symbol": news.stock_code(name) or market.resolve_name(name)}
                elif parsed.path == "/api/flow":
                    payload = market.fund_flow(symbol, refresh)
                elif parsed.path == "/api/compare":
                    days = params.get("days", ["60"])[0]
                    if days not in {"20", "60", "120"}:
                        raise ValueError("可对比 20、60 或 120 个交易日。")
                    payload = market.compare(symbol, int(days))
                else:
                    payload = market.quote_for(symbol, params.get("period", ["day"])[0], refresh)
                self.send_json(payload)
            except ValueError as exc:
                self.send_json({"error": str(exc)}, 400)
            except market.MarketError as exc:
                self.send_json({"error": str(exc)}, 502)
            except sqlite3.Error:
                self.send_json({"error": "行情缓存暂不可用，请稍后重试。"}, 503)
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
