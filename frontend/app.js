const API = "/api";
const $ = selector => document.querySelector(selector);
const initialWatch = ["600519", "300750", "000001", "002594", "601318"];
const aliases = new Map(Object.entries({
  贵州茅台: "600519", 宁德时代: "300750", 平安银行: "000001", 比亚迪: "002594", 中国平安: "601318",
  招商银行: "600036", 中芯国际: "688981", 五粮液: "000858", 中信证券: "600030", 工商银行: "601398"
}));
const exchanges = {SSE: "沪", SZSE: "深", BSE: "京"};
const watchKey = "nova.watchlist.v3";
const state = {
  current: "600519", query: "600519", quote: null, newsRequest: 0,
  watchlist: initialWatch, stocks: new Map(), editing: false, auto: true,
  settings: {period: "day", ma: true, boll: false, macd: true}
};
try {
  const saved = JSON.parse(localStorage.getItem(watchKey));
  if (Array.isArray(saved)) state.watchlist = [...new Set(saved.filter(s => typeof s === "string" && /^\d{6}$/.test(s)))].slice(0, 10);
} catch { /* Storage can be disabled. */ }

const numeric = new Map();
function number(value, digits = 2) {
  if (value == null || !Number.isFinite(value)) return "—";
  if (!numeric.has(digits)) numeric.set(digits, new Intl.NumberFormat("zh-CN", {minimumFractionDigits: digits, maximumFractionDigits: digits}));
  return numeric.get(digits).format(value);
}
function signed(value, suffix = "") {
  return value == null ? "—" : (value > 0 ? "+" : "") + number(value) + suffix;
}
function compact(value, digits = 2) {
  if (value == null) return "—";
  if (value >= 1e8) return number(value / 1e8, digits) + "亿";
  if (value >= 1e4) return number(value / 1e4, digits) + "万";
  return number(value, 0);
}
const color = value => value > 0 ? "up" : value < 0 ? "down" : "";
function element(tag, className, value) {
  const el = document.createElement(tag);
  el.className = className;
  if (value != null) el.textContent = value;
  return el;
}

let toastTimer;
function toast(message) {
  const node = $("#toast");
  node.textContent = message;
  node.classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => node.classList.remove("visible"), 2600);
}

const pending = new Map();
async function api(route, params, success, failure) {
  pending.get(route)?.abort();
  const controller = new AbortController();
  pending.set(route, controller);
  try {
    const response = await fetch(API + "/" + route + "?" + new URLSearchParams(params), {signal: controller.signal});
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "请求失败，请重试。");
    if (!controller.signal.aborted) success(data);
  } catch (error) {
    if (!controller.signal.aborted) failure(error.message === "Failed to fetch" ? "无法连接本地行情服务。" : error.message);
  } finally {
    if (pending.get(route) === controller) pending.delete(route);
  }
}

function sparkline(trend, id, positive) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  node.setAttribute("class", "spark");
  node.setAttribute("viewBox", "0 0 100 40");
  node.setAttribute("preserveAspectRatio", "none");
  node.setAttribute("aria-hidden", "true");
  const min = Math.min(...trend), spread = Math.max(...trend) - min || 1;
  const path = trend.map((price, i) => (i ? "L" : "M") + (i * 100 / Math.max(1, trend.length - 1)).toFixed(1) + " " + (34 - (price - min) / spread * 28).toFixed(1)).join(" ");
  const tone = positive ? "#ff626f" : "#26d698";
  // The path, gradient ID and color are numeric or locally generated.
  node.innerHTML = '<defs><linearGradient id="s' + id + '" x1="0" x2="0" y1="0" y2="1"><stop stop-color="' + tone + '" stop-opacity=".3"/><stop offset="1" stop-color="' + tone + '" stop-opacity="0"/></linearGradient></defs>' +
    '<path d="' + path + ' L100 40 L0 40Z" stroke="none" fill="url(#s' + id + ')"/><path d="' + path + '" stroke="' + tone + '" stroke-width="1.6"/>';
  return node;
}
function renderMarket(data) {
  const host = $("#market-list");
  host.replaceChildren();
  data.indices.forEach((index, i) => {
    const item = element("div", "index");
    const label = element("div", "index-name", index.name);
    label.append(element("small", index.stale ? "stale" : "", index.stale ? "历史缓存" : index.symbol));
    const numbers = element("div", "index-numbers " + color(index.change), number(index.price));
    numbers.append(element("span", "", signed(index.change_percent, "%")));
    const info = element("div", "");
    info.append(label, numbers);
    item.append(info);
    if (!index.unavailable) {
      item.title = index.source + " · " + index.updated_at + " · 最近 " + index.trend.length + " 个交易日";
      item.append(sparkline(index.trend, i, index.change >= 0));
    }
    host.append(item);
  });
  state.stocks = new Map(data.stocks.map(stock => [stock.symbol, stock]));
  for (const stock of data.stocks) if (stock.name) aliases.set(stock.name, stock.symbol);
  renderWatch();
}
function loadMarket(refresh = false) {
  return api("market", {symbols: state.watchlist.join(","), refresh: +refresh}, renderMarket, message => {
    $("#market-list").replaceChildren(element("span", "muted", message));
    state.stocks.clear();
    renderWatch();
  });
}
function renderWatch() {
  const host = $("#watch-items");
  host.replaceChildren();
  $("#watch-count").textContent = state.watchlist.length;
  $("#edit-watch").textContent = state.editing ? "完成" : "管理";
  const included = state.watchlist.includes(state.current);
  $("#add-current").setAttribute("aria-pressed", String(included));
  $("#add-current span").textContent = included ? "已自选" : "加入自选";
  $("#add-current").title = included ? "移出自选" : "加入自选";
  $("#add-current").setAttribute("aria-label", $("#add-current").title);
  if (!state.watchlist.length) host.append(element("div", "muted", "点击股票旁的星标加入自选。"));
  for (const symbol of state.watchlist) {
    const selected = symbol === state.current;
    let stock = state.stocks.get(symbol);
    if (selected && state.quote && (!stock?.fetched_at || state.quote.fetched_at >= stock.fetched_at)) stock = state.quote;
    const row = element("button", "watch-row" + (selected ? " current" : ""));
    const name = element("span", "watch-stock", stock?.name || symbol);
    name.append(element("small", stock?.stale ? "stale" : "", stock?.stale ? symbol + " · 缓存" : symbol));
    const price = element("span", "", number(stock?.price));
    const pct = element("span", state.editing ? "pct up" : "pct " + color(stock?.change),
      state.editing ? "移除" : signed(stock?.change_percent, "%"));
    row.append(name, price, pct);
    row.title = stock?.updated_at ? stock.source + " · " + stock.updated_at : "查询 " + symbol;
    row.onclick = () => state.editing ? toggleWatch(symbol) : search(symbol);
    host.append(row);
  }
}
function toggleWatch(symbol) {
  const remove = state.watchlist.includes(symbol);
  if (!remove && state.watchlist.length >= 10) return toast("最多添加 10 只，可在自选管理中移除。");
  state.watchlist = remove ? state.watchlist.filter(s => s !== symbol) : [symbol, ...state.watchlist];
  if (!state.watchlist.length) state.editing = false;
  try { localStorage.setItem(watchKey, JSON.stringify(state.watchlist)); } catch { toast("浏览器未开启本地存储"); }
  renderWatch();
  loadMarket();
}

function loadCompare(clear = false) {
  if (clear) {
    charts.compare(null);
    $("#compare-values").replaceChildren();
    $("#compare-status").textContent = "正在对齐交易日…";
  }
  return api("compare", {symbol: state.current, days: $("#compare-days").value}, data => {
    const last = data.points.at(-1);
    const legend = $("#compare-values");
    legend.replaceChildren();
    for (const [name, pct] of [[data.name, last.stock], ["沪深300", last.index]]) {
      const item = element("span", "", name);
      item.append(element("b", color(pct), signed(pct, "%")));
      legend.append(item);
    }
    charts.compare(data);
    const delta = last.stock - last.index;
    $("#compare-status").textContent = (data.stale ? "历史缓存 · " : "") + (data.points.length - 1) +
      " 日涨幅差 " + signed(delta) + " 个百分点";
    $("#compare-status").title = data.points[0].date + " 至 " + last.date + "，按共同交易日收盘价计算，未复权。";
  }, message => {
    charts.compare(null);
    $("#compare-values").replaceChildren();
    $("#compare-status").textContent = message;
  });
}

function loadFlow(clear = false, refresh = false) {
  const status = $("#flow-status");
  const host = $("#flow-values");
  if (clear) {
    host.replaceChildren();
    status.textContent = "正在读取资金流向…";
    charts.flow(null);
  }
  return api("flow", {symbol: state.current, refresh: +refresh}, data => {
    const last = data.points.at(-1);
    status.textContent = data.name + " · " + data.source + (data.stale ? " · 历史缓存" : "") + " · 单位 万元";
    host.replaceChildren();
    const values = [[last.date + " 净流入", last.net]];
    if (data.points.length > 1) values.push([data.points.length + " 日合计", data.total]);
    for (const [label, amount] of values) {
      const field = element("span", "", label);
      field.append(element("b", color(amount), signed(amount / 10000)));
      host.append(field);
    }
    charts.flow(data);
  }, message => {
    status.textContent = message;
    host.replaceChildren();
    charts.flow(null);
  });
}
function renderSignals(bars) {
  const list = $("#signal-list");
  list.replaceChildren();
  $("#signal-period").textContent = $('[data-period][aria-pressed="true"]').textContent;
  for (let i = bars.length - 1; i >= 0 && list.childElementCount < 3; i--) {
    const bar = bars[i];
    if (!bar.spike) continue;
    const row = element("button", "");
    row.append(element("span", "", bar.time), element("span", color(bar.pct), signed(bar.pct, "%")),
      element("b", "", number(bar.volume_ratio) + "×"));
    row.onclick = () => {
      $(".plot").scrollIntoView({behavior: "smooth", block: "center"});
      charts.locate(i);
    };
    list.append(row);
  }
  if (!list.childElementCount) list.append(element("span", "muted", "当前序列未发现异常放量。"));
}
function renderQuote(data, reset) {
  state.quote = data;
  state.current = data.symbol;
  aliases.set(data.name, data.symbol);
  $("#chart-status").hidden = true;
  $("#snapshot").hidden = false;
  $("#add-current").disabled = false;
  $("#copy-symbol").disabled = false;
  $("#company-name").textContent = data.name;
  $("#company-symbol").textContent = data.symbol;
  $("#exchange").textContent = exchanges[data.exchange];
  const status = data.stale ? "连接失败，显示历史缓存" : data.cached ? "缓存" : "采集";
  const time = data.fetched_at.slice(0, 19).replace("T", " ");
  $("#quote-meta").classList.toggle("stale", data.stale);
  $("#quote-meta").title = "行情时间 " + data.updated_at + " · 采集时间 " + time + "（北京时间）";
  $("#quote-meta").textContent = data.source + "  ·  " + data.bars.at(-1).time.slice(0, 10) + "  ·  " + status + " " +
    (data.stale ? time : time.slice(11)) + "  ·  不复权";
  $("#price-box").className = color(data.change);
  $("#price-value").textContent = number(data.price);
  $("#change-value").textContent = signed(data.change);
  $("#change-percent").textContent = signed(data.change_percent, "%");
  $("#limit").textContent = data.limit || "";
  $("#price-box").title = data.limit_up > 0 && data.limit_down > 0 ?
    "涨停价 " + number(data.limit_up) + " · 跌停价 " + number(data.limit_down) : "";
  for (const key of ["open", "high", "low", "previous"]) {
    const field = $("#" + key);
    field.textContent = number(data[key]);
    field.className = data.previous == null ? "" : color(data[key] - data.previous);
  }
  $("#volume").textContent = compact(data.volume) + "手";
  $("#amount").textContent = data.amount == null ? "—" : compact(data.amount) + "元";
  const period = $('[data-period][aria-pressed="true"]').textContent;
  $("#chart-caption").textContent = period + " · " + data.bars.length + (state.settings.period === "time" ? " 个分钟点" : " 根 K 线") + " · 滚轮缩放，拖动平移";
  charts.draw(data, state.settings, reset);
  renderSignals(data.bars);
  renderWatch();
}

function loadQuote({refresh = false, reset = false} = {}) {
  const period = state.settings.period === "time" ? "1m" : state.settings.period;
  const status = $("#chart-status");
  if (reset || !state.quote) {
    state.quote = null;
    $("#snapshot").hidden = true;
    $("#add-current").disabled = true;
    $("#copy-symbol").disabled = true;
    $("#company-name").textContent = state.current;
    for (const selector of ["#company-symbol", "#exchange", "#quote-meta", "#price-legend", "#macd-legend", "#volume-legend", "#signal-list", "#signal-period", "#chart-caption"]) $(selector).replaceChildren();
    charts.clear();
    status.hidden = false;
    status.textContent = "正在获取行情…";
    renderWatch();
  }
  $("#refresh-quote").disabled = true;
  return api("quote", {symbol: state.current, period, refresh: +refresh}, data => {
    $("#refresh-quote").disabled = false;
    renderQuote(data, reset);
  }, message => {
    $("#refresh-quote").disabled = false;
    if (state.quote) {
      $("#quote-meta").classList.add("stale");
      $("#quote-meta").textContent = "更新失败，保留 " + state.quote.fetched_at.slice(0, 19).replace("T", " ") + " 的行情";
      return;
    }
    const retry = element("button", "", "重新请求");
    retry.onclick = () => loadQuote({refresh: true});
    status.replaceChildren(element("span", "", message), retry);
    status.hidden = false;
  });
}

function selectNav(hash) {
  document.querySelectorAll("nav a").forEach(link => link.classList.toggle("selected", link.hash === hash));
}
function search(input, scroll = true) {
  const value = input.normalize("NFKC").trim();
  if (!value || [...value].length > 64 || /[\u0000-\u001f\u007f<>]/.test(value)) return toast("请输入有效的股票代码或资讯关键词");
  const symbol = aliases.get(value) || (/^(?:(?:sh|sz|bj))?\d{6}(?:\.(?:sh|sz|bj))?$/i.test(value) ? value : null);
  if (!symbol && /^\d+$/.test(value)) return toast("请输入 6 位 A 股代码");
  pending.get("resolve")?.abort();
  $("#ticker-input").value = "";
  if (!symbol) {
    $("#ticker-input").placeholder = "正在匹配公司名称…";
    const done = data => showSearch(value, data.symbol, scroll);
    api("resolve", {q: value}, done, () => done({symbol: null}));
    return;
  }
  showSearch(value, symbol, scroll);
}
function showSearch(value, symbol, scroll) {
  $("#ticker-input").placeholder = "股票代码 / 公司名 / 资讯关键词";
  clearTimeout(toastTimer);
  $("#toast").classList.remove("visible");
  state.query = symbol || value;
  $("#news-query").textContent = state.query;
  $("#news-list").replaceChildren();
  loadNews();
  history.replaceState(null, "", "#" + encodeURIComponent(state.query));
  if (symbol) {
    state.current = symbol;
    loadResearch(symbol);
    selectNav("#overview");
    loadQuote({reset: true});
    loadCompare(true);
    loadFlow(true);
    if (scroll) window.scrollTo({top: 0, behavior: "smooth"});
  } else {
    selectNav("#news");
    $("#news").scrollIntoView({behavior: "smooth", block: "start"});
    toast("正在检索资讯 · 查看行情可输入 6 位股票代码");
  }
}
async function refreshMarket(manual = false) {
  if (pending.has("quote") || pending.has("market")) {
    if (manual) toast("正在获取行情…");
    return;
  }
  loadFlow(false, manual);
  await Promise.all([loadQuote({refresh: manual}), loadMarket(manual)]);
  if (state.quote) loadCompare();
}
$("#search-form").onsubmit = event => { event.preventDefault(); search($("#ticker-input").value); };
$("#news-kind").onchange = $("#news-sort").onchange = () => loadNews();
$("#refresh-news").onclick = () => loadNews({refresh: true});
$("#refresh-quote").onclick = () => refreshMarket(true);
$("#compare-days").onchange = () => loadCompare(true);
$("#copy-symbol").onclick = async () => {
  try { await navigator.clipboard.writeText(state.current); toast(state.current + " 已复制"); }
  catch { toast("股票代码 " + state.current); }
};
$("#add-current").onclick = () => toggleWatch(state.current);
$("#edit-watch").onclick = () => { state.editing = !state.editing; renderWatch(); };
$("#reset-zoom").onclick = () => charts.draw(state.quote, state.settings, true);
$("#auto").onclick = () => {
  state.auto = !state.auto;
  $("#auto").setAttribute("aria-pressed", String(state.auto));
  toast(state.auto ? "已开启每 60 秒刷新行情" : "已暂停自动刷新");
};
function expand() {
  const active = document.body.classList.toggle("expanded");
  $("#expand").title = active ? "退出放大（Esc）" : "放大图表";
  $("#expand").setAttribute("aria-label", $("#expand").title);
}
$("#expand").onclick = expand;
document.addEventListener("keydown", event => {
  if (event.key === "Escape" && document.body.classList.contains("expanded")) expand();
  if (event.key === "/" && event.target.tagName !== "INPUT" && !document.body.classList.contains("expanded")) {
    event.preventDefault();
    $("#ticker-input").focus();
  }
});
document.querySelectorAll("nav a").forEach(link => link.onclick = event => {
  event.preventDefault();
  selectNav(link.hash);
  if (link.hash === "#overview") window.scrollTo({top: 0, behavior: "smooth"});
  else $(link.hash).scrollIntoView({behavior: "smooth", block: "start"});
});
document.querySelectorAll("[data-topic]").forEach(button => button.onclick = () => search(button.dataset.topic));
document.querySelectorAll("[data-period]").forEach(button => button.onclick = () => {
  if (button.dataset.period === state.settings.period) return;
  state.settings.period = button.dataset.period;
  document.querySelectorAll("[data-period]").forEach(b => b.setAttribute("aria-pressed", String(button === b)));
  loadQuote({reset: true});
});
document.querySelectorAll("[data-toggle]").forEach(button => button.onclick = () => {
  const key = button.dataset.toggle;
  state.settings[key] = !state.settings[key];
  button.setAttribute("aria-pressed", String(state.settings[key]));
  charts.draw(state.quote, state.settings);
});
function clock() {
  $("#clock").textContent = new Date().toLocaleTimeString("zh-CN", {timeZone: "Asia/Shanghai", hour12: false});
}
clock();
setInterval(clock, 1000);
setInterval(() => { if (state.auto && !document.hidden) refreshMarket(); }, 60000);
renderWatch();
loadMarket();
let initialQuery = "600519";
try { initialQuery = decodeURIComponent(location.hash.slice(1)) || initialQuery; } catch { /* Ignore malformed URL encoding. */ }
if (!aliases.has(initialQuery) && !/^(?:(?:sh|sz|bj))?\d{6}(?:\.(?:sh|sz|bj))?$/i.test(initialQuery)) {
  loadQuote({reset: true});
  loadCompare(true);
  loadFlow(true);
  loadResearch(state.current);
}
search(initialQuery, false);
