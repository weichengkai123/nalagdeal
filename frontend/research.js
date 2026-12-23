let researchGraph;
let researchEvents = [];

function renderResearchEvent() {
  const event = researchEvents[Number($("#event-select").value)];
  if (!event) return;
  const bar = event.response;
  const polarity = event.tags.length ? (event.score > 0 ? "偏利好" : event.score < 0 ? "偏利空" : "多空混合") : "未识别倾向";
  const labels = [
    [event.title.length > 8 ? event.title.slice(0, 8) + "…" : event.title, event.published.slice(0, 10)],
    [polarity, "文本得分 " + event.score],
    [bar ? bar.signal : "观察窗口", bar ? bar.date : event.status]
  ];
  const host = $("#event-graph");
  host.hidden = false;
  if (!researchGraph) {
    researchGraph = echarts.init(host);
    new ResizeObserver(() => researchGraph.resize()).observe(host);
  }
  researchGraph.resize();
  const data = labels.map(([name, detail], i) => ({
    id: String(i), name: name + "\n" + detail, x: i * 100, y: 0,
    itemStyle: {color: ["#203a50", "#29443c", "#433953"][i]}
  }));
  researchGraph.setOption({animation:false, series:[{
    type:"graph", layout:"none", left:"16%", right:"16%", top:"48%", bottom:"52%",
    symbol:"roundRect", symbolSize:[Math.min(140, host.clientWidth * .28),56],
    label:{show:true, color:"#eff5ff", lineHeight:19, fontSize:11},
    edgeSymbol:["none","arrow"], edgeSymbolSize:8, lineStyle:{color:"#69d4c1",opacity:1},
    data, links:[{source:"0",target:"1"},{source:"1",target:"2",lineStyle:{type:"dashed"}}]
  }]},true);
  const detail = $("#event-detail");
  const link = document.createElement("a");
  link.href = event.url; link.target = "_blank"; link.rel = "noopener noreferrer";
  link.textContent = event.title + " ↗";
  const evidence = document.createElement("p");
  evidence.textContent = event.source + " · " + event.published + " · " + (event.tags.join("、") || "无词典命中");
  const metrics = document.createElement("p");
  metrics.textContent = bar ? bar.date + " 收盘 " + number(bar.close) + " 元，涨跌 " + signed(bar.pct,"%") +
    "，前 5 根均量比 " + number(bar.ratio) + "，MA5 " + number(bar.ma5) + "，MACD 柱 " + number(bar.macd,3) +
    "。异动阈值为涨跌幅绝对值 ≥ 3% 或成交量 ≥ 前 5 根均量的 2 倍。" : event.status;
  detail.replaceChildren(link,evidence,metrics);
}

function loadResearch(symbol) {
  const report = $("#research-report"), select = $("#event-select");
  researchEvents = [];
  select.hidden = true;
  $("#event-graph").hidden = true;
  $("#event-detail").replaceChildren();
  report.textContent = "正在对齐 " + symbol + " 的资讯与日线…";
  $("#research-refresh").onclick = () => loadResearch(symbol);
  api("research",{symbol}, data => {
    report.textContent = data.name + " · 行情截至 " + data.quote_date + "。" + data.report +
      (data.stale ? " 行情使用历史缓存。" : "") + (data.degraded ? " 部分资讯源不可用，样本覆盖受限。" : "");
    researchEvents = data.events;
    select.replaceChildren(...researchEvents.map((event,i) => new Option(event.published + " · " + event.title,String(i))));
    select.hidden = !researchEvents.length;
    select.onchange = renderResearchEvent;
    if (researchEvents.length) {
      const best = researchEvents.findIndex(e => e.tags.length && e.response && e.response.signal !== "常规波动");
      select.selectedIndex = Math.max(0,best);
      renderResearchEvent();
    }
  }, message => {report.textContent = message;});
}
