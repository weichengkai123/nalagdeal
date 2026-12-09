const API = "/api";
const $ = (selector) => document.querySelector(selector);
const state = { current: "600519", query: "600519", quote: null, range: "1D", newsRequest: 0, watchlist: ["600519", "300750", "000001"] };
const fallbackQuotes = {
  "600519": { name: "贵州茅台", price: 1488, change: 8.42 },
  "300750": { name: "宁德时代", price: 258.31, change: 3.16 },
  "000001": { name: "平安银行", price: 11.42, change: -0.18 },
};
const number = (value, digits = 2) => Number(value).toLocaleString("zh-CN", { minimumFractionDigits: digits, maximumFractionDigits: digits });
let toastTimer;

function toast(message) {
  const element = $("#toast");
  element.textContent = message;
  element.classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => element.classList.remove("visible"), 2200);
}

async function loadQuote(query) {
  const value = query.trim();
  if (!value) return toast("请输入股票代码或关键词");
  if ([...value].length > 64 || /[\u0000-\u001f\u007f<>]/.test(value)) return toast("关键词格式不正确（最多 64 个字符）");
  state.query = value;
  $("#ticker-input").value = value;
  $("#news-query").textContent = value;
  history.replaceState(null, "", `#${encodeURIComponent(value)}`);
  loadNews();
  const code = value.toUpperCase().match(/^(?:(?:SH|SZ|BJ))?(\d{6})(?:\.(?:SH|SZ|BJ))?$/)?.[1];
  if (!code && !/^[A-Z0-9.^-]{1,12}$/i.test(value)) {
    $("#quote-card").hidden = true;
    $("#news").scrollIntoView({ behavior: "smooth", block: "start" });
    return;
  }
  $("#quote-card").hidden = false;
  try {
    const response = await fetch(`${API}/quote?symbol=${encodeURIComponent(code || value.toUpperCase())}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "行情暂不可用");
    state.current = data.symbol;
    state.quote = data;
    renderQuote(data);
    $("#track-symbol").textContent = data.symbol;
    history.replaceState(null, "", `#${data.symbol}`);
  } catch (error) { toast(error.message || "行情暂不可用"); }
}

function renderQuote(data) {
  $("#company-name").textContent = data.name;
  $("#company-symbol").textContent = `${data.exchange}: ${data.symbol}`;
  $("#company-sector").textContent = data.sector;
  $("#company-logo").textContent = data.name.slice(0, 1);
  $("#currency-symbol").textContent = data.currency === "CNY" ? "¥" : "$";
  $("#price-value").textContent = number(data.price);
  const positive = data.change >= 0;
  $("#price-change").classList.toggle("positive", positive);
  $("#price-change").classList.toggle("negative", !positive);
  $(".change-arrow").textContent = positive ? "↗" : "↘";
  const currency = data.currency === "CNY" ? "¥" : "$";
  $("#change-value").textContent = `${positive ? "+" : "−"}${currency}${number(Math.abs(data.change))} (${positive ? "+" : "−"}${number(Math.abs(data.change_percent))}%)`;
  $("#market-cap").textContent = data.market_cap;
  $("#volume").textContent = data.volume;
  $("#avg-volume").textContent = data.avg_volume;
  $("#day-range").textContent = `${currency}${number(data.day_range[0])} – ${currency}${number(data.day_range[1])}`;
  drawChart(data.series);
}

function drawChart(series) {
  const samples = state.range === "1D" ? 48 : state.range === "1W" ? 32 : state.range === "1M" ? 25 : 36;
  const values = series.slice(-samples), width = 760, height = 186, left = 4, right = 46, top = 13, bottom = 13;
  const low = Math.min(...values), high = Math.max(...values), pad = (high - low) * .24 || 1, min = low - pad, max = high + pad;
  const x = (i) => left + i / Math.max(values.length - 1, 1) * (width - left - right);
  const y = (value) => top + (max - value) / (max - min) * (height - top - bottom);
  const line = values.map((point, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(point).toFixed(1)}`).join(" ");
  const area = `${line} L${x(values.length - 1).toFixed(1)},${height - bottom} L${left},${height - bottom} Z`;
  const guides = [.18, .5, .82].map((p) => {
    const yy = top + (height - top - bottom) * p;
    return `<line class="chart-grid-line" x1="${left}" y1="${yy}" x2="${width - 2}" y2="${yy}"/><text class="chart-value-label" x="${width - 1}" y="${yy - 3}" text-anchor="end">${number(max - (max - min) * p)}</text>`;
  }).join("");
  $("#chart-period-label").textContent = state.range;
  $("#price-chart").innerHTML = `<svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="chart-fill" x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stop-color="#b9ef6c" stop-opacity=".18"/><stop offset="100%" stop-color="#b9ef6c" stop-opacity="0"/></linearGradient></defs>${guides}<path class="chart-area" d="${area}"/><path class="chart-glow" d="${line}"/><path class="chart-line" d="${line}"/><circle cx="${x(values.length - 1)}" cy="${y(values.at(-1))}" r="4" class="chart-marker"/></svg>`;
}

function formatDate(value) {
  if (!value) return "时间未知";
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "时间未知" : date.toLocaleString("zh-CN", { month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit" });
}

function renderNews(data) {
  const host = $("#news-list");
  host.replaceChildren();
  host.setAttribute("aria-busy", "false");
  const items = data.items || [];
  $("#news-count").textContent = `匹配 ${data.total || 0} 条 · 共存储 ${data.stored_total || 0} 条`;
  if (!items.length) {
    const empty = document.createElement("div");
    empty.className = "news-empty";
    empty.textContent = data.unavailable ? "资讯源暂时无法连接，数据库中也还没有此搜索的历史结果。稍后重试即可。" : `暂无与“${data.query}”匹配的信息，试试公司代码或更具体的关键词。`;
    host.append(empty);
  }
  for (const item of items) {
    const article = document.createElement("article");
    article.className = "news-item";
    const top = document.createElement("div");
    top.className = "news-item-top";
    const badge = document.createElement("span");
    badge.className = `news-source ${item.kind === "announcement" ? "announcement" : ""}`;
    badge.textContent = item.kind === "announcement" ? "上市公司公告" : "财经新闻";
    const publisher = document.createElement("span");
    publisher.className = "news-publisher";
    publisher.textContent = item.publisher || item.source || "公开资讯";
    const time = document.createElement("time");
    time.dateTime = item.published_at || "";
    time.textContent = formatDate(item.published_at);
    top.append(badge, publisher, time);
    const title = document.createElement("a");
    title.className = "news-title";
    title.href = item.url || "#";
    title.target = "_blank";
    title.rel = "noopener noreferrer";
    title.textContent = item.title;
    article.append(top, title);
    if (item.summary) {
      const summary = document.createElement("p");
      summary.className = "news-summary";
      summary.textContent = item.summary;
      article.append(summary);
    }
    host.append(article);
  }
  const bad = (data.providers || []).filter((provider) => !provider.ok);
  const failed = $("#news-providers");
  failed.replaceChildren();
  if (bad.length) {
    const note = document.createElement("span");
    note.textContent = `暂不可用：${bad.map((provider) => provider.name).join("、")}`;
    failed.append(note);
  } else {
    const note = document.createElement("span");
    note.textContent = "数据源连接正常 · 自动缓存 5 分钟";
    failed.append(note);
  }
  const status = data.unavailable ? "资讯源暂不可用，显示已存档的搜索结果" : data.degraded ? "部分资讯源暂不可用，已显示当前可用内容" : data.cached ? "来自最近一次抓取的结果" : `抓取完成 · 新增 ${data.inserted} 条 · 展示 ${items.length} 条`;
  $("#news-status-text").textContent = status;
  const suffix = data.last_success_at ? `最近成功连接：${formatDate(data.last_success_at)}` : "本次没有资讯源连接成功";
  $("#news-updated").textContent = `${suffix} · 摘要经过文本清洗；点击标题打开来源原文。`;
}

async function loadNews({ refresh = false } = {}) {
  const requestId = ++state.newsRequest;
  const host = $("#news-list");
  host.setAttribute("aria-busy", "true");
  $("#news-status-text").textContent = refresh ? "正在向公开数据源重新抓取…" : "正在获取公开资讯…";
  const params = new URLSearchParams({ q: state.query, limit: "12", kind: $("#news-kind").value, sort: $("#news-sort").value });
  if (refresh) params.set("refresh", "1");
  try {
    const response = await fetch(`${API}/news?${params}`);
    const data = await response.json();
    if (requestId !== state.newsRequest) return;
    if (!response.ok) throw new Error(data.error || "资讯查询失败");
    renderNews(data);
  } catch (error) {
    if (requestId !== state.newsRequest) return;
    host.setAttribute("aria-busy", "false");
    host.replaceChildren();
    const message = document.createElement("div");
    message.className = "news-empty";
    message.textContent = error.message || "资讯服务暂时不可用，请稍后重试。";
    host.append(message);
    $("#news-status-text").textContent = "查询失败";
  }
}

async function loadMarket() {
  try {
    const response = await fetch(`${API}/market`);
    const data = await response.json();
    $("#market-list").innerHTML = data.indices.map((index) => `<div class="index-item"><div class="index-label"><span class="index-symbol">${index.symbol}</span><span class="index-name">${index.name}</span></div><span class="index-value">${index.value}</span><span class="index-change ${index.positive ? "up" : "down"}">${index.change}</span></div>`).join("");
  } catch { $("#market-list").textContent = "演示指数暂不可用"; }
}

function loadWatchlist() {
  const host = $("#watch-items");
  host.replaceChildren();
  for (const symbol of state.watchlist) {
    const data = fallbackQuotes[symbol] || { name: `${symbol} A 股`, price: 42.5, change: .83 };
    const item = document.createElement("button");
    item.type = "button";
    item.className = "watch-item";
    item.setAttribute("aria-label", `查询 ${symbol}`);
    const icon = document.createElement("span"); icon.className = "watch-icon"; icon.textContent = data.name.slice(0, 1);
    const label = document.createElement("span"); label.className = "watch-name";
    const ticker = document.createElement("strong"); ticker.textContent = symbol;
    const name = document.createElement("span"); name.textContent = data.name;
    label.append(ticker, name);
    const value = document.createElement("span"); value.className = "watch-value";
    const price = document.createElement("strong"); price.textContent = `¥${number(data.price)}`;
    const change = document.createElement("span"); change.className = data.change >= 0 ? "up" : "down"; change.textContent = `${data.change >= 0 ? "+" : "−"}${number(Math.abs(data.change))}%`;
    value.append(price, change); item.append(icon, label, value);
    item.addEventListener("click", () => loadQuote(symbol));
    host.append(item);
  }
}

$("#search-form").addEventListener("submit", (event) => { event.preventDefault(); loadQuote($("#ticker-input").value); });
document.querySelectorAll(".popular-chip").forEach((button) => button.addEventListener("click", () => loadQuote(button.dataset.symbol)));
$("#news-kind").addEventListener("change", () => loadNews());
$("#news-sort").addEventListener("change", () => loadNews());
$("#refresh-news").addEventListener("click", () => loadNews({ refresh: true }));
$("#refresh-quote").addEventListener("click", () => { if (state.quote) renderQuote(state.quote); toast("行情是模拟数据"); });
$("#copy-symbol").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText(state.current); toast(`${state.current} 已复制`); }
  catch { toast(`股票代码：${state.current}`); }
});
$("#add-current").addEventListener("click", () => {
  if (state.watchlist.includes(state.current)) return toast(`${state.current} 已在自选里`);
  state.watchlist.unshift(state.current); loadWatchlist(); toast(`${state.current} 已加入自选`);
});
$("#view-all").addEventListener("click", () => toast(`共有 ${state.watchlist.length} 只自选`));
document.querySelectorAll(".range-button").forEach((button) => button.addEventListener("click", () => {
  document.querySelectorAll(".range-button").forEach((other) => { other.classList.toggle("active", other === button); other.setAttribute("aria-selected", other === button ? "true" : "false"); });
  state.range = button.dataset.range;
  if (state.quote) drawChart(state.quote.series);
}));

loadMarket();
loadWatchlist();
let initialQuery = "600519";
try { initialQuery = decodeURIComponent(location.hash.slice(1)) || initialQuery; } catch { /* Ignore a malformed browser hash. */ }
loadQuote(initialQuery);
