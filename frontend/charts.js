/* All plotted financial values come from the API. Only layout and zoom live here. */
const charts = (() => {
  const red = "#ff626f", green = "#26d698", teal = "#57e3cc", amber = "#f5bd61";
  const blue = "#6da8ff", purple = "#bb8bff", muted = "#8e9cb1";
  const ma = [["ma5", "MA5", amber], ["ma10", "MA10", blue], ["ma20", "MA20", purple]];
  const boll = [["boll_upper", "上轨", "#ff91c5"], ["boll_mid", "中轨", "#d0dae9"], ["boll_lower", "下轨", "#6ce9de"]];
  const chartNode = document.querySelector("#price-chart");
  const comparisonNode = document.querySelector("#compare-chart");
  const flowNode = document.querySelector("#flow-chart");
  const main = echarts.init(chartNode);
  const comparison = echarts.init(comparisonNode);
  let flowChart;
  const guide = {color: "#677892", type: "dashed", width: 1};
  const tip = {
    trigger: "axis", confine: true, renderMode: "richText", backgroundColor: "#172131f5",
    borderColor: "#384658", borderWidth: 1, padding: [9, 12], transitionDuration: 0,
    textStyle: {fontSize: 12, lineHeight: 20, color: "#e7edf8"},
    axisPointer: {type: "cross", lineStyle: guide, crossStyle: guide,
      label: {color: "#fff", backgroundColor: "#3e5369", fontSize: 11, precision: 2}}
  };
  let zoom = null;
  let quote = null;
  let lines = [];
  let options;

  function line(name, color, data, grid = 0, width = 1.45) {
    return {name, type: "line", xAxisIndex: grid, yAxisIndex: grid, data, showSymbol: false,
      itemStyle: {color}, lineStyle: {color, width}, emphasis: {disabled: true}, z: 4};
  }

  function gradient(color) {
    return new echarts.graphic.LinearGradient(0, 0, 0, 1, [
      {offset: 0, color: color + "46"}, {offset: 1, color: color + "00"}
    ]);
  }

  function legend(id, fields) {
    const node = document.getElementById(id);
    node.replaceChildren(...fields.map(([text, color]) => {
      const element = document.createElement("span");
      element.textContent = text;
      if (color) element.style.color = color;
      return element;
    }));
  }

  function showLegends(bar) {
    if (!bar) return;
    const isTime = options.period === "time";
    const fields = lines.map(([key, label, color]) => [label + "  " + number(bar[key]), color]);
    if (isTime) fields.unshift(["分时  " + number(bar.close), teal]);
    legend("price-legend", fields);
    const volumes = [["成交量  " + compact(bar.volume) + "手"]];
    if (bar.volume_ratio != null) volumes.push(["前 5 均量比  " + number(bar.volume_ratio) + "×", bar.spike ? amber : muted]);
    if (chartNode.clientWidth > 410 || bar.spike) volumes.push(["▲ 放量", amber]);
    legend("volume-legend", volumes);
    legend("macd-legend", options.macd ? [
      ["MACD (12,26,9)"], ["DIF  " + number(bar.dif, 3), blue],
      ["DEA  " + number(bar.dea, 3), amber], ["柱  " + number(bar.macd, 3), bar.macd >= 0 ? red : green]
    ] : []);
  }

  function tooltip(items) {
    const bar = quote?.bars.find(b => b.time === items[0]?.axisValue) || quote?.bars[items[0]?.dataIndex];
    if (!bar) return "";
    return [
      bar.time + "   " + signed(bar.pct, "%"),
      "开  " + number(bar.open) + "    收  " + number(bar.close),
      "高  " + number(bar.high) + "    低  " + number(bar.low),
      "成交量   " + number(bar.volume, 0) + " 手",
      ...(bar.amount == null ? [] : ["成交额   " + compact(bar.amount) + "元"]),
      ...(bar.spike ? ["▲ 放量   " + number(bar.volume_ratio) + " 倍"] : [])
    ].join("\n");
  }

  function draw(data, settings, reset = false) {
    if (!data?.bars.length) return;
    quote = data;
    options = {...settings};
    const {bars} = data;
    const isTime = options.period === "time";
    const small = chartNode.clientWidth < 550;
    const h = chartNode.clientHeight;
    const dates = bars.map(b => b.time);
    const count = isTime ? bars.length : (small ? 42 : 85);
    if (reset || !zoom) zoom = {start: Math.max(0, 100 * (bars.length - count) / Math.max(1, bars.length - 1)), end: 100};
    lines = [...(options.ma ? ma : []), ...(options.boll ? boll : [])];
    showLegends(bars.at(-1));
    const priceTop = Math.max(10, $("#price-legend").offsetHeight + 8);
    const bottom = h - 51;
    const macdHeight = options.macd ? Math.round(h * .138) : 0;
    const macdTop = bottom - macdHeight;
    const macdLabel = macdTop - $("#macd-legend").offsetHeight - 6;
    const volumeEnd = options.macd ? macdLabel - 10 : bottom;
    const volumeTop = volumeEnd - Math.round(h * .145);
    const volumeLabel = volumeTop - $("#volume-legend").offsetHeight - 7;
    $("#volume-legend").style.top = volumeLabel + "px";
    $("#macd-legend").style.top = macdLabel + "px";
    const right = small ? 53 : 68;
    const grids = [{top: priceTop, height: volumeLabel - priceTop - 13}, {top: volumeTop, height: volumeEnd - volumeTop}];
    if (options.macd) grids.push({top: macdTop, height: macdHeight});
    const grid = grids.map(g => ({...g, left: 3, right}));
    const axisIndices = grid.map((_, i) => i);
    const xAxis = grid.map((_, i) => ({
      type: "category", data: dates, gridIndex: i, boundaryGap: true, axisTick: {show: false},
      axisLine: {onZero: false, lineStyle: {color: "#2a3444"}},
      axisPointer: {label: {show: i === grid.length - 1}},
      axisLabel: {
        show: i === grid.length - 1, showMinLabel: false, hideOverlap: true, color: muted, fontSize: 11, margin: 9,
        formatter: t => data.period === "day" ? t.slice(2).replaceAll("-", "/") : data.period === "1m" ? t.slice(11) : t.slice(5)
      }
    }));
    const yAxis = grid.map((_, i) => ({
      type: "value", scale: i === 0, gridIndex: i, position: "right", splitNumber: i === 0 ? 5 : 2,
      axisLabel: {color: muted, fontSize: 11, hideOverlap: true, margin: 8,
        formatter: v => i === 1 ? compact(v, 1) : String(Number(v.toFixed(i === 2 ? 4 : 2)))},
      splitLine: {show: true, lineStyle: {color: "#25303f", type: i ? "dashed" : "solid"}},
      ...(i === 1 ? {min: 0, max: r => (r.max || 1) * 1.18} : {})
    }));
    const price = isTime
      ? {...line("分时", teal, bars.map(b => b.close), 0, 1.7), areaStyle: {color: gradient(teal)}}
      : {name: "K线", type: "candlestick", data: bars.map(b => [b.open, b.close, b.low, b.high]),
         itemStyle: {color: red, color0: green, borderColor: red, borderColor0: green, borderColorDoji: "#b1bece"},
         barMaxWidth: 20, emphasis: {disabled: true}};
    const spikes = bars.flatMap((b, i) => b.spike ? [{coord: [dates[i], b.volume]}] : []);
    const series = [
      price,
      ...lines.map(([key, label, color]) => line(label, color, bars.map(b => b[key]))),
      {type: "bar", name: "成交量", xAxisIndex: 1, yAxisIndex: 1, barMaxWidth: 20, barWidth: "64%",
        data: bars.map(b => ({value: b.volume, itemStyle: {color: b.close >= b.open ? red : green, opacity: .84}})),
        markPoint: {symbol: "triangle", symbolSize: 7, symbolOffset: [0, -6], silent: true,
          itemStyle: {color: amber}, label: {show: false}, data: spikes}}
    ];
    if (options.macd) series.push(
      {type: "bar", name: "MACD", xAxisIndex: 2, yAxisIndex: 2, barMaxWidth: 7, barWidth: "40%",
       data: bars.map(b => ({value: b.macd, itemStyle: {color: b.macd >= 0 ? red : green}}))},
      line("DIF", blue, bars.map(b => b.dif), 2), line("DEA", amber, bars.map(b => b.dea), 2)
    );
    const common = {xAxisIndex: axisIndices, minValueSpan: Math.min(7, bars.length - 1), ...zoom};
    main.setOption({
      animation: false, grid, xAxis, yAxis, series, axisPointer: {link: [{xAxisIndex: "all"}]},
      tooltip: {...tip, formatter: tooltip},
      dataZoom: [
        {...common, type: "inside", zoomOnMouseWheel: true, moveOnMouseMove: true, preventDefaultMouseMove: false},
        {...common, type: "slider", height: 18, bottom: 1, left: 3, right, showDetail: false, brushSelect: false,
          borderColor: "#263447", backgroundColor: "#141e2b", fillerColor: "#46cdbc25",
          handleStyle: {color: "#8cbece", borderColor: "#8cbece"},
          dataBackground: {lineStyle: {color: "#557287"}, areaStyle: {color: "#324356"}},
          selectedDataBackground: {lineStyle: {color: teal}, areaStyle: {color: "#2b7168"}}}
      ]
    }, true);
  }

  main.on("updateAxisPointer", event => {
    const i = event.axesInfo?.find(a => a.axisDim === "x")?.value;
    if (quote) showLegends(quote.bars[i] || quote.bars.at(-1));
  });
  let pointer;
  main.getZr().on("mousemove", e => { pointer = {x: e.offsetX, y: e.offsetY}; });
  main.on("globalout", () => {
    pointer = null;
    if (quote) showLegends(quote.bars.at(-1));
  });
  main.on("datazoom", event => {
    const next = event.batch?.[0] || event;
    if (next.start != null && next.end != null) zoom = {start: next.start, end: next.end};
    // The candle under a stationary cursor changes as the axis zooms.
    if (pointer) main.dispatchAction({type: "updateAxisPointer", ...pointer});
  });

  function locate(index) {
    if (!quote) return;
    const last = quote.bars.length - 1;
    const size = chartNode.clientWidth < 550 ? 24 : 50;
    const start = Math.max(0, Math.min(index - size / 2, last - size));
    pointer = null;
    zoom = {start: 100 * start / last, end: Math.min(100, 100 * (start + size) / last)};
    main.dispatchAction({type: "dataZoom", ...zoom});
    main.dispatchAction({type: "showTip", seriesIndex: 0, dataIndex: index});
    showLegends(quote.bars[index]);
  }

  function compare(data) {
    comparison.clear();
    if (!data) return;
    const points = data.points;
    comparison.setOption({
      animation: false, grid: {left: 1, right: 17, top: 12, bottom: 6, containLabel: true},
      xAxis: {type: "category", data: points.map(p => p.date), boundaryGap: false,
        axisLine: {show: false}, axisTick: {show: false},
        axisLabel: {color: muted, fontSize: 10, hideOverlap: true, formatter: date => date.slice(5)}},
      yAxis: {type: "value", splitNumber: 3, axisLabel: {color: muted, fontSize: 10, formatter: "{value}%"},
        splitLine: {lineStyle: {type: "dashed", color: "#2a3443"}}},
      tooltip: {...tip, axisPointer: {type: "line", lineStyle: guide}, formatter: items => {
        const p = points[items[0].dataIndex];
        return p.date + "\n个股    " + signed(p.stock, "%") + "\n沪深300    " + signed(p.index, "%");
      }},
      series: [
        {...line("个股", teal, points.map(p => p.stock), 0, 2), areaStyle: {color: gradient(teal)}},
        line("沪深300", "#9992ff", points.map(p => p.index), 0, 1.7)
      ]
    });
  }
  function flow(data) {
    if (!data) {
      flowChart?.clear();
      return;
    }
    flowNode.style.display = "block";
    if (!flowChart) flowChart = echarts.init(flowNode);
    flowChart.resize();
    const points = data.points;
    flowChart.setOption({
      animation: false, grid: {left: 0, right: 4, top: 12, bottom: 4, containLabel: true},
      xAxis: {type: "category", data: points.map(p => p.date), axisTick: {show: false},
        axisLine: {lineStyle: {color: "#43536a"}},
        axisLabel: {color: muted, fontSize: 11, hideOverlap: true, formatter: date => date.slice(5)}},
      yAxis: {type: "value", splitNumber: 4,
        axisLabel: {color: muted, fontSize: 10, formatter: v => number(v, 0)},
        splitLine: {lineStyle: {type: "dashed", color: "#2a3443"}}},
      tooltip: {...tip, axisPointer: {type: "shadow"}, formatter: items => {
        const p = points[items[0].dataIndex];
        return p.date + "\n主力净流入   " + signed(p.net / 10000, " 万元");
      }},
      series: [{type: "bar", barWidth: "53%", barMaxWidth: 28,
        data: points.map(p => ({value: p.net / 10000, itemStyle: {color: p.net >= 0 ? red : green}}))}]
    });
  }
  new ResizeObserver(() => {
    if (chartNode.clientWidth && chartNode.clientHeight) {
      main.resize();
      if (quote) draw(quote, options);
    }
  }).observe(chartNode);
  new ResizeObserver(() => { if (comparisonNode.clientWidth) comparison.resize(); }).observe(comparisonNode);
  new ResizeObserver(() => { if (flowNode.clientWidth && flowNode.clientHeight) flowChart?.resize(); }).observe(flowNode);
  return {draw, locate, compare, flow, clear() { quote = null; main.clear(); }};
})();
