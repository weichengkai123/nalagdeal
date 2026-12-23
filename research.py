"""Rule-based financial event extraction and daily event windows."""
from bisect import bisect_left, bisect_right
from datetime import datetime, time
import re

import market
import news

RULES = [
    ("业绩改善", 1, r"扭亏为盈|业绩预增|净利(?:润)?(?:同比)?(?:大增|增长)|盈利增长"),
    ("业绩承压", -1, r"业绩预减|首亏|续亏|净利(?:润)?(?:同比)?(?:下降|下滑)|亏损扩大"),
    ("股东回报", 1, r"分红|派息|派现|回购股份|股份回购"),
    ("增持", 1, r"增持"), ("减持", -1, r"减持"),
    ("订单", 1, r"中标|签署重大合同"), ("监管风险", -1, r"立案调查|行政处罚|财务造假"),
    ("债务风险", -1, r"债务违约|逾期未偿"), ("经营风险", -1, r"停产|重大诉讼"),
]
NEGATION = re.compile(r"(?:未|无|没有|否认|取消|终止|不)(?:发生|进行|计划|实施|存在|再|予以)?$")


def extract(item, name, code):
    title = item["title"]
    clauses = re.split(r"[。！？；;\n]", item.get("summary") or "")
    passages = [title] + [s for s in clauses if name in s or code in s]
    tags, votes = [], []
    for label, polarity, pattern in RULES:
        for s in passages:
            hit = next((m for m in re.finditer(pattern, s)
                        if not NEGATION.search(s[max(0, m.start()-8):m.start()])), None)
            if hit:
                tags.append(label + "（" + hit.group() + "）")
                votes.append(polarity)
                break
    return tags, round(sum(votes) / len(votes), 2) if votes else 0


def analyze(quote, feed, now):
    bars = quote["bars"]
    dates = [b["time"] for b in bars]
    events = []
    for item in feed["items"]:
        try:
            ts = datetime.fromisoformat(item["published_at"]).astimezone(market.CHINA)
        except (ValueError, TypeError, KeyError):
            continue
        if ts > now:
            continue
        day = ts.date().isoformat()
        # Announcements carry a notice date only. Use the following session.
        preopen = item["kind"] != "announcement" and time(0) < ts.time() < time(9, 30)
        i = (bisect_left if preopen else bisect_right)(dates, day)
        tags, score = extract(item, quote["name"], quote["symbol"])
        event = dict(title=item["title"], url=item["url"], source=item["source"],
                     published=day if item["kind"] == "announcement" else ts.strftime("%Y-%m-%d %H:%M"),
                     tags=tags, score=score, response=None, status="等待后续完整交易日")
        if day < dates[0]:
            event["status"] = "超出行情窗口"
        elif i < len(bars):
            b = bars[i]
            observed = datetime.fromisoformat(quote["fetched_at"]).astimezone(market.CHINA)
            last_stamp = quote.get("quote_time") or quote["fetched_at"].replace("T", " ")
            settled = (i < len(bars) - 1 or dates[i] < observed.date().isoformat()
                       or (dates[i] == last_stamp[:10] and last_stamp[11:16] >= "15:00"))
            if settled:
                pct = b["pct"]
                if pct is None:
                    event["status"] = "缺少涨跌幅基准"
                else:
                    event.update(status="已对齐", response=dict(date=dates[i], pct=pct,
                        ratio=b["volume_ratio"], macd=b["macd"], ma5=b["ma5"], close=b["close"],
                        signal="、".join(x for x in ["上涨异动" if pct >= 3 else "下跌异动" if pct <= -3 else "", "异常放量" if b["spike"] else ""] if x) or "常规波动"))
        events.append(event)
    matched = {e["response"]["date"]: e["response"] for e in events if e["response"]}
    scored = [e["score"] for e in events if e["tags"]]
    index = round(100*sum(scored)/len(scored)) if scored else None
    report = f"本次纳入 {len(events)} 条有发布日期的资讯，其中 {len(scored)} 条命中事件词典。"
    if index is not None:
        report += f"已识别事件的平均情绪指数为 {index:+d}（范围 −100 至 +100）。"
    if matched:
        last = matched[max(matched)]
        report += f" 已对齐 {len(matched)} 个不同交易日，其中 {sum(v['signal'] != '常规波动' for v in matched.values())} 日达到异动阈值。最近的观察日 {last['date']} 涨跌 {last['pct']:+.2f}%，MACD 柱值 {last['macd']:+.3f}。"
        group = [e["score"] for e in events if e["response"] == last and e["tags"]]
        if group:
            relation = sum(group)*last["pct"]
            report += " 当组文本倾向与随后价格变化" + ("同向。" if relation > 0 else "反向。" if relation < 0 else "方向不明确。")
    else:
        report += " 当前样本缺少可配对的完整行情。"
    return dict(symbol=quote["symbol"], name=quote["name"], report=report, events=events,
                quote_date=dates[-1], stale=quote["stale"], degraded=feed["degraded"] or feed["unavailable"])


def research(symbol):
    quote = market.quote_for(symbol)
    code = quote["symbol"]
    feed = news.get_news(code, 50, company_name=quote["name"])
    return analyze(quote, feed, datetime.now(market.CHINA))
