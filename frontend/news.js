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
  $("#news-updated").textContent = `${suffix} · 点击标题可查看原文。`;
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


