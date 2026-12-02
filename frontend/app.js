const API = "/api";
const $ = (selector) => document.querySelector(selector);
const state = { current: "AAPL", quote: null, range: "1D", watchlist: ["NVDA", "MSFT", "TSLA", "AMZN"] };
const fallbackQuotes = {
  NVDA: { name: "NVIDIA Corporation", price: 141.23, change: 3.67, change_percent: 2.67 },
  MSFT: { name: "Microsoft Corporation", price: 412.28, change: -1.34, change_percent: -0.32 },
  TSLA: { name: "Tesla, Inc.", price: 345.81, change: 8.42, change_percent: 2.50 },
  AMZN: { name: "Amazon.com, Inc.", price: 221.42, change: 2.18, change_percent: 0.99 },
};
const number = (value, digits = 2) => Number(value).toLocaleString("en-US", { minimumFractionDigits: digits, maximumFractionDigits: digits });
let toastTimer;

function toast(message) {
  const element = $("#toast");
  element.textContent = message;
  element.classList.add("visible");
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => element.classList.remove("visible"), 2100);
}

async function loadQuote(symbol) {
  const ticker = symbol.trim().toUpperCase();
  if (!/^[A-Z0-9.^-]{1,12}$/.test(ticker)) {
    toast("Enter a valid ticker symbol");
    return;
  }
  const button = $(".search-form button");
  button.classList.add("loading");
  try {
    const response = await fetch(`${API}/quote?symbol=${encodeURIComponent(ticker)}`);
    const data = await response.json();
    if (!response.ok) throw new Error(data.error || "Could not load this ticker");
    state.current = ticker;
    state.quote = data;
    renderQuote(data);
    $("#ticker-input").value = ticker;
    $("#track-symbol").textContent = ticker;
    history.replaceState(null, "", `#${ticker}`);
  } catch (error) {
    toast(error.message || "Could not reach the market API");
  } finally {
    button.classList.remove("loading");
  }
}

function renderQuote(data) {
  $("#company-name").textContent = data.name;
  $("#company-symbol").textContent = `${data.exchange}: ${data.symbol}`;
  $("#company-sector").textContent = data.sector;
  $("#company-logo").textContent = data.symbol.slice(0, 1);
  $("#price-value").textContent = number(data.price);
  const positive = data.change >= 0;
  const changeNode = $("#price-change");
  changeNode.classList.toggle("positive", positive);
  changeNode.classList.toggle("negative", !positive);
  $(".change-arrow").textContent = positive ? "↗" : "↘";
  $("#change-value").textContent = `${positive ? "+" : "−"}$${number(Math.abs(data.change))} (${positive ? "+" : "−"}${number(Math.abs(data.change_percent))}%)`;
  $("#market-cap").textContent = data.market_cap;
  $("#volume").textContent = data.volume;
  $("#avg-volume").textContent = data.avg_volume;
  $("#day-range").textContent = `$${number(data.day_range[0])} – $${number(data.day_range[1])}`;
  drawChart(data.series, state.range);
}

function drawChart(series, range) {
  const samples = range === "1D" ? 48 : range === "1W" ? 32 : range === "1M" ? 25 : 36;
  const values = series.slice(-samples);
  const width = 760;
  const height = 186;
  const left = 4;
  const right = 46;
  const top = 13;
  const bottom = 13;
  const low = Math.min(...values);
  const high = Math.max(...values);
  const pad = (high - low) * 0.24 || 1;
  const min = low - pad;
  const max = high + pad;
  const x = (i) => left + (i / Math.max(values.length - 1, 1)) * (width - left - right);
  const y = (value) => top + ((max - value) / (max - min)) * (height - top - bottom);
  const line = values.map((point, i) => `${i ? "L" : "M"}${x(i).toFixed(1)},${y(point).toFixed(1)}`).join(" ");
  const area = `${line} L${x(values.length - 1).toFixed(1)},${height - bottom} L${left},${height - bottom} Z`;
  const lastX = x(values.length - 1);
  const lastY = y(values.at(-1));
  const guideLines = [0.18, 0.5, 0.82].map((p) => {
    const yy = top + (height - top - bottom) * p;
    const label = `$${number(max - (max - min) * p)}`;
    return `<line class="chart-grid-line" x1="${left}" y1="${yy}" x2="${width - 2}" y2="${yy}"/><text class="chart-value-label" x="${width - 1}" y="${yy - 3}" text-anchor="end">${label}</text>`;
  }).join("");
  $("#chart-period-label").textContent = range;
  $("#price-chart").innerHTML = `<svg viewBox="0 0 ${width} ${height}" preserveAspectRatio="none" aria-hidden="true"><defs><linearGradient id="chart-fill" x1="0" x2="0" y1="0" y2="1"><stop offset="0%" stop-color="#b9ef6c" stop-opacity=".18"/><stop offset="100%" stop-color="#b9ef6c" stop-opacity="0"/></linearGradient></defs>${guideLines}<path class="chart-area" d="${area}"/><path class="chart-glow" d="${line}"/><path class="chart-line" d="${line}"/><circle cx="${lastX}" cy="${lastY}" r="4" class="chart-marker"/></svg>`;
}

async function loadMarket() {
  try {
    const response = await fetch(`${API}/market`);
    const data = await response.json();
    $("#market-list").innerHTML = data.indices.map((index) => `<div class="index-item"><div class="index-label"><span class="index-symbol">${index.symbol}</span><span class="index-name">${index.name}</span></div><span class="index-value">${index.value}</span><span class="index-change ${index.positive ? "up" : "down"}">${index.change}</span></div>`).join("");
  } catch {
    $("#market-list").innerHTML = `<div class="ribbon-loading">Market feed unavailable · retry shortly</div>`;
  }
}

async function loadWatchlist() {
  const host = $("#watch-items");
  host.innerHTML = state.watchlist.map((ticker) => {
    const item = fallbackQuotes[ticker] || { name: `${ticker} Holdings`, price: 42.5, change: 0.83, change_percent: 1.98 };
    const up = item.change >= 0;
    return `<div class="watch-item" data-symbol="${ticker}" tabindex="0" role="button" aria-label="View ${ticker}"><span class="watch-icon">${ticker.slice(0, 1)}</span><span class="watch-name"><strong>${ticker}</strong><span>${item.name}</span></span><span class="watch-value"><strong>$${number(item.price)}</strong><span class="${up ? "up" : "down"}">${up ? "+" : "−"}${number(Math.abs(item.change_percent))}%</span></span></div>`;
  }).join("");
  host.querySelectorAll(".watch-item").forEach((item) => {
    item.addEventListener("click", () => loadQuote(item.dataset.symbol));
    item.addEventListener("keydown", (event) => { if (event.key === "Enter" || event.key === " ") loadQuote(item.dataset.symbol); });
  });
}

$("#search-form").addEventListener("submit", (event) => {
  event.preventDefault();
  loadQuote($("#ticker-input").value);
});
document.querySelectorAll(".popular-chip").forEach((chip) => chip.addEventListener("click", () => loadQuote(chip.dataset.symbol)));
document.querySelectorAll(".range-button").forEach((button) => button.addEventListener("click", () => {
  document.querySelectorAll(".range-button").forEach((other) => { other.classList.toggle("active", other === button); other.setAttribute("aria-selected", other === button ? "true" : "false"); });
  state.range = button.dataset.range;
  if (state.quote) drawChart(state.quote.series, state.range);
}));
$("#refresh-quote").addEventListener("click", () => { loadQuote(state.current); toast("Quote refreshed"); });
$("#copy-symbol").addEventListener("click", async () => {
  try { await navigator.clipboard.writeText(state.current); toast(`${state.current} copied to clipboard`); }
  catch { toast(`Ticker: ${state.current}`); }
});
$("#add-current").addEventListener("click", () => {
  if (state.watchlist.includes(state.current)) { toast(`${state.current} is already on your radar`); return; }
  state.watchlist.unshift(state.current);
  loadWatchlist();
  toast(`${state.current} added to your watchlist`);
});
$("#view-all").addEventListener("click", () => toast(`Tracking ${state.watchlist.length} symbols`));

loadMarket();
loadWatchlist();
loadQuote(location.hash.slice(1) || "AAPL");
