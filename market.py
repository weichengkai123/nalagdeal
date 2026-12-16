"""Public A-share bars (unadjusted, CNY, lots), local cache and indicators."""
from __future__ import annotations

import json
import logging
import math
import os
import re
import sqlite3
import threading
from http.client import HTTPException
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen

CHINA = timezone(timedelta(hours=8))
CACHE = Path(os.getenv("MARKET_DB_PATH", str(Path(__file__).parent / "data" / "market.sqlite3")))
TIMEOUT = float(os.getenv("MARKET_FETCH_TIMEOUT", "5"))
TTL = int(os.getenv("MARKET_CACHE_SECONDS", "30"))
PERIODS = {"day": 101, "1m": 1, "5m": 5, "15m": 15, "30m": 30, "60m": 60}
INDICES = {"sh000001": "上证指数", "sz399001": "深证成指", "sz399006": "创业板指", "sh000300": "沪深300"}
EXCHANGES = {"sh": "SSE", "sz": "SZSE", "bj": "BSE"}
LOCKS = [threading.Lock() for _ in range(64)]
POOL = ThreadPoolExecutor(max_workers=5)
BAR_LIMIT = 320
SOURCE_ERRORS = (OSError, HTTPException, ValueError, KeyError, TypeError, IndexError, AttributeError, OverflowError)


class MarketError(Exception):
    """Neither a valid response nor a matching archived snapshot is available."""


def security(symbol: str) -> str:
    match = re.fullmatch(r"(?:(sh|sz|bj))?([0-9]{6})(?:\.(sh|sz|bj))?", symbol.strip().lower())
    if not match:
        raise ValueError("请输入 6 位 A 股代码，例如 600519。")
    prefix, code, suffix = match.groups()
    if code.startswith(("60", "688", "689")):
        exchange = "sh"
    elif code.startswith(("00", "30")):
        exchange = "sz"
    elif code.startswith(("4", "8", "92")):
        exchange = "bj"
    else:
        raise ValueError("不支持该股票代码，请输入沪深京 A 股代码。")
    if (prefix and suffix) or (prefix or suffix or exchange) != exchange:
        raise ValueError("交易所与 A 股代码不匹配。")
    return exchange + code


def fetch_json(url: str, timeout=TIMEOUT) -> dict:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json"})
    with urlopen(req, timeout=timeout) as response:
        raw = response.read(2_000_001)
    if len(raw) > 2_000_000:
        raise ValueError("行情响应过大")
    return json.loads(raw)


def resolve_name(name: str) -> str | None:
    """Only an exact A-share name match may redirect a keyword to a stock."""
    query = urlencode({"input": name, "type": 14, "count": 10})
    try:
        data = fetch_json("https://searchapi.eastmoney.com/api/suggest/get?" + query, min(TIMEOUT, 2))
        for item in data["QuotationCodeTable"]["Data"] or []:
            if item["Classify"] == "AStock" and item["Name"].casefold() == name.casefold():
                return security(item["Code"])[2:]
    except SOURCE_ERRORS:
        pass
    return None


def number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else None
    except (TypeError, ValueError, OverflowError):
        return None


def normalize(rows, period: str) -> list[dict]:
    """Both adapters supply time, open, close, high, low, volume, [amount, change]."""
    unique = {}
    for row in rows:
        try:
            stamp = row[0]
            if period != "day" and stamp.isdigit():
                stamp = datetime.strptime(stamp, "%Y%m%d%H%M").strftime("%Y-%m-%d %H:%M")
            datetime.strptime(stamp, "%Y-%m-%d" if period == "day" else "%Y-%m-%d %H:%M")
            op, close, high, low, volume = map(number, row[1:6])
            if not (0 < low <= min(op, close) <= max(op, close) <= high and volume >= 0):
                continue
            unique[stamp] = dict(time=stamp, open=op, close=close, high=high, low=low,
                                 volume=volume, amount=number(row[6]) if len(row) > 6 else None,
                                 change=number(row[7]) if len(row) > 7 else None)
        except (TypeError, ValueError, IndexError, AttributeError):
            continue
    if not unique:
        raise ValueError("没有有效的 K 线")
    return [unique[t] for t in sorted(unique)[-BAR_LIMIT:]]


def eastmoney(key: str, period: str) -> dict:
    query = urlencode({
        "secid": f"{int(key.startswith('sh'))}.{key[2:]}", "klt": PERIODS[period],
        "fqt": 0, "end": "20500101", "lmt": BAR_LIMIT,
        "fields1": "f1,f2,f3,f4,f5,f6", "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61",
    })
    data = fetch_json("https://push2his.eastmoney.com/api/qt/stock/kline/get?" + query)["data"]
    if data["code"] != key[2:] or not data["name"]:
        raise ValueError("代码不匹配")
    rows = (line.split(",") for line in data["klines"])
    bars = normalize([row[:7] + row[9:10] for row in rows], period)
    return dict(name=data["name"], source="东方财富", bars=bars)


def tencent(key: str, period: str) -> dict:
    field = "day" if period == "day" else f"m{PERIODS[period]}"
    if period == "day":
        url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={key},day,,,{BAR_LIMIT},"
    else:
        url = f"https://ifzq.gtimg.cn/appstock/app/kline/mkline?param={key},{field},,{BAR_LIMIT}"
    data = fetch_json(url)["data"][key]
    quote = data["qt"][key]
    if quote[2] != key[2:] or not quote[1]:
        raise ValueError("代码不匹配")
    bars = normalize([row[:6] for row in data[field]], period)
    result = dict(name=quote[1], source="腾讯证券", bars=bars)
    # Quote fields refer to the current session, never apply them to an older candle.
    if len(quote) > 37 and quote[30][:8] == bars[-1]["time"][:10].replace("-", ""):
        result["quote_time"] = datetime.strptime(quote[30], "%Y%m%d%H%M%S").isoformat(" ")
        previous = number(quote[4])
        if previous and previous > 0:
            result["previous"] = previous
            if period == "day":
                bars[-1]["change"] = round(bars[-1]["close"] - previous, 2)
        # The session high/low and turnover are quoted independently of the
        # sampled minute bars. Rounding every bar before summing loses lots.
        if number(quote[37]) is not None:
            result["session_amount"] = float(quote[37]) * 10000
            if period == "day":
                bars[-1]["amount"] = result["session_amount"]
        for field, idx in (("session_volume", 6), ("session_high", 33), ("session_low", 34)):
            if number(quote[idx]) and float(quote[idx]) > 0:
                result[field] = float(quote[idx])
        if len(quote) > 48:
            result["limit_up"], result["limit_down"] = number(quote[47]), number(quote[48])
    return result


def eastmoney_flow(key: str, period: str) -> dict:
    query = urlencode({
        "secid": f"{int(key.startswith('sh'))}.{key[2:]}", "klt": 101, "lmt": 20,
        "fields1": "f1,f2,f3,f7", "fields2": "f51,f52,f53,f54,f55,f56,f57,f58,f59,f60,f61,f62,f63",
    })
    try:
        data = fetch_json("https://push2his.eastmoney.com/api/qt/stock/fflow/daykline/get?" + query)["data"]
    except SOURCE_ERRORS:
        data = None
    if not data or not data.get("klines"):
        # The separate intraday endpoint can return just the current session.
        data = fetch_json("https://push2.eastmoney.com/api/qt/stock/fflow/kline/get?" + query)["data"]
    if data["code"] != key[2:]:
        raise ValueError("资金数据代码不匹配")
    daily = {}
    for line in data["klines"]:
        date, net, *_ = line.split(",")
        datetime.strptime(date, "%Y-%m-%d")
        amount = number(net)
        if amount is not None:
            daily[date] = amount
    if not daily:
        raise ValueError("无资金流向记录")
    points = [dict(date=date, net=daily[date]) for date in sorted(daily)[-20:]]
    return dict(source="东方财富", name=data["name"], points=points,
                total=round(sum(p["net"] for p in points), 2))


def eastmoney_limits(key: str, period: str) -> dict:
    query = urlencode({"secid": f"{int(key.startswith('sh'))}.{key[2:]}", "fltt": 2,
                       "fields": "f51,f52,f57,f86"})
    data = fetch_json("https://push2.eastmoney.com/api/qt/stock/get?" + query, min(2, TIMEOUT))["data"]
    if data["f57"] != key[2:]:
        raise ValueError("限价代码不匹配")
    return dict(date=datetime.fromtimestamp(int(data["f86"]), CHINA).date().isoformat(),
                limit_up=number(data["f51"]), limit_down=number(data["f52"]))


def read_cache(key, period):
    CACHE.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(CACHE)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS snapshots (
            code TEXT, period TEXT, payload TEXT NOT NULL, PRIMARY KEY(code, period))""")
        row = db.execute("SELECT payload FROM snapshots WHERE code=? AND period=?", (key, period)).fetchone()
    return json.loads(row[0]) if row else None


def save_cache(key, period, payload):
    with closing(sqlite3.connect(CACHE)) as db, db:
        db.execute("INSERT OR REPLACE INTO snapshots VALUES(?,?,?)",
                   (key, period, json.dumps(payload, ensure_ascii=False, allow_nan=False)))


def cached_fetch(key, period, providers, refresh=False, ttl=TTL) -> dict:
    with LOCKS[hash((key, period)) % len(LOCKS)]:
        cached = read_cache(key, period)
        if cached and not refresh:
            age = datetime.now(CHINA) - datetime.fromisoformat(cached["fetched_at"])
            if 0 <= age.total_seconds() < ttl:
                return dict(cached, cached=True)
        for provider in providers:
            try:
                result = provider(key, period)
            except SOURCE_ERRORS as exc:
                logging.warning("%s %s %s: %s", getattr(provider, "__name__", "provider"), key, period, exc)
                continue
            result.update(symbol=key[2:], exchange=EXCHANGES[key[:2]], period=period,
                          cached=False, stale=False, fetched_at=datetime.now(CHINA).isoformat(timespec="seconds"))
            save_cache(key, period, result)
            return result
        if cached:
            return dict(cached, cached=True, stale=True)
        kind = "资金流向" if period == "flow" else "行情"
        raise MarketError(f"{key[2:]} 暂无可用{kind}，请检查代码或稍后重试。")


def snapshot(key: str, period="day", refresh=False) -> dict:
    if period not in PERIODS:
        raise ValueError("不支持该行情周期。")
    # Tencent includes a same-session quote, while Eastmoney has more complete
    # historical coverage for Beijing listings.
    providers = (eastmoney, tencent) if key.startswith("bj") else (tencent, eastmoney)
    return cached_fetch(key, period, providers, refresh)


def fund_flow(symbol: str, refresh=False) -> dict:
    return cached_fetch(security(symbol), "flow", (eastmoney_flow,), refresh, ttl=300)


def indicators(bars: list[dict]) -> None:
    """Calculate on the entire available history, before the UI zooms in."""
    closes, volumes = [], []
    fast = slow = bars[0]["close"]
    dea = 0.0
    for bar in bars:
        price, volume = bar["close"], bar["volume"]
        prev = closes[-1] if closes else None
        if bar["change"] is not None:
            prev = round(price - bar["change"], 4)
        bar["pct"] = round((price / prev - 1) * 100, 2) if prev and prev > 0 else None
        closes.append(price)
        for n in (5, 10, 20):
            bar[f"ma{n}"] = round(sum(closes[-n:]) / n, 4) if len(closes) >= n else None
        bar["boll_mid"] = bar["ma20"]
        bar["boll_upper"] = bar["boll_lower"] = None
        if len(closes) >= 20:
            mid = sum(closes[-20:]) / 20
            std = math.sqrt(sum((x - mid) ** 2 for x in closes[-20:]) / 20)
            bar["boll_upper"], bar["boll_lower"] = round(mid + 2 * std, 4), round(mid - 2 * std, 4)
        fast += 2 / 13 * (price - fast)
        slow += 2 / 27 * (price - slow)
        dif = fast - slow
        dea += 2 / 10 * (dif - dea)
        bar.update(dif=round(dif, 5), dea=round(dea, 5), macd=round(2 * (dif - dea), 5))
        # Compare against five *preceding* bars. Including this bar would damp spikes.
        avg = sum(volumes[-5:]) / 5 if len(volumes) >= 5 else 0
        bar["volume_ratio"] = round(volume / avg, 3) if avg else None
        bar["spike"] = bool(avg and volume >= 2 * avg)
        volumes.append(volume)


def summary(data: dict) -> dict:
    bars = data["bars"]
    last = bars[-1]
    session = [b for b in bars if b["time"][:10] == last["time"][:10]]
    first = session[0]
    previous = data.get("previous")
    if not previous and first["change"] is not None:
        previous = round(first["close"] - first["change"], 2)
    if not previous and len(bars) > len(session):
        previous = bars[-len(session)-1]["close"]
    price = last["close"]
    amount = sum(b["amount"] for b in session) if all(b["amount"] is not None for b in session) else None
    limit = None
    if price == data.get("limit_up"):
        limit = "涨停"
    elif price == data.get("limit_down"):
        limit = "跌停"
    return dict(price=price, previous=previous, open=first["open"],
                high=data.get("session_high", max(b["high"] for b in session)),
                low=data.get("session_low", min(b["low"] for b in session)),
                volume=data.get("session_volume", sum(b["volume"] for b in session)),
                amount=data.get("session_amount", amount), limit=limit,
                change=round(price - previous, 2) if previous else None,
                change_percent=round((price / previous - 1) * 100, 2) if previous else None,
                updated_at=data.get("quote_time", last["time"]))


def quote_for(symbol: str, period="day", refresh=False) -> dict:
    key = security(symbol)
    data = snapshot(key, period, refresh)
    if not data["stale"] and data["source"] == "东方财富":
        # Daily limits are exchange-specific. Never infer them from a fixed percentage.
        try:
            limits = cached_fetch(key, "limits", (eastmoney_limits,), ttl=900)
            if limits["date"] == data["bars"][-1]["time"][:10]:
                data.update(limit_up=limits["limit_up"], limit_down=limits["limit_down"])
        except MarketError:
            pass
    indicators(data["bars"])
    overview = summary(data)
    if period == "1m":
        # Warm up MA/MACD on prior minutes if supplied, then show only the latest day.
        day = data["bars"][-1]["time"][:10]
        data["bars"] = [b for b in data["bars"] if b["time"].startswith(day)]
    return {**data, **overview, "mock": False, "currency": "CNY", "volume_unit": "手"}


def market_overview(symbols: list[str], refresh=False) -> dict:
    if len(symbols) > 10:
        raise ValueError("一次最多查询 10 只自选股。")
    keys = [*INDICES, *dict.fromkeys(security(s) for s in symbols)]

    def item(key):
        try:
            data = snapshot(key, refresh=refresh)
        except MarketError:
            return dict(symbol=key[2:], name=INDICES.get(key, key[2:]), unavailable=True)
        fields = ("symbol", "name", "source", "cached", "stale", "fetched_at")
        return {**{k: data[k] for k in fields}, **summary(data),
                "trend": [b["close"] for b in data["bars"][-24:]]}

    values = list(POOL.map(item, keys))
    return dict(indices=values[:len(INDICES)], stocks=values[len(INDICES):], mock=False)


def compare(symbol: str, days: int) -> dict:
    if days not in (20, 60, 120):
        raise ValueError("可对比 20、60 或 120 个交易日。")
    stock = snapshot(security(symbol))
    index = snapshot("sh000300")
    benchmark = {b["time"]: b["close"] for b in index["bars"]}
    paired = [(b["time"], b["close"], benchmark[b["time"]]) for b in stock["bars"] if b["time"] in benchmark]
    paired = paired[-days - 1:]
    if len(paired) < 2:
        raise MarketError("个股与沪深 300 的共同交易日不足。")
    _, base, base_index = paired[0]
    points = [dict(date=t, stock=round((price / base - 1) * 100, 2),
                   index=round((value / base_index - 1) * 100, 2)) for t, price, value in paired]
    return dict(symbol=stock["symbol"], name=stock["name"], points=points,
                stale=stock["stale"] or index["stale"])
