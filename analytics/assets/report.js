// The exported backtest report. Styling and components come from ui/design/
// (inlined ahead of this script by analytics/page.py): token, alpha,
// chartOptions, panel, cards, stats, dataTable, monthlyGrid, distribution, themeSwitch.
(() => {
  const report = JSON.parse(document.getElementById("report-data").textContent);
  const chartData = JSON.parse(document.getElementById("chart-data").textContent);
  const extended = report.extended;
  const content = document.getElementById("report");
  const wholeFormat = numberFormat(0);
  const priceFormat = numberFormat(2);
  const percentFormat = { type: "custom", formatter: value => `${value.toFixed(1)}%` };

  // Charts are drawn once the page is in the document, and again when the theme
  // changes, so every colour is read afresh.
  const mounted = [];

  function mountChart(host, build, { log = false } = {}) {
    const entry = { host, build, log, chart: null };
    mounted.push(entry);
    return entry;
  }

  function draw(entry) {
    entry.chart?.remove();
    const chart = LightweightCharts.createChart(entry.host, chartOptions());
    entry.build(chart);
    if (entry.log) chart.priceScale("right", 0).applyOptions({ mode: LightweightCharts.PriceScaleMode.Logarithmic });
    chart.timeScale().fitContent();
    entry.chart = chart;
  }

  function chartBox(className, label) {
    const box = el("div", "chart-box");
    const host = el("div", `chart ${className}`);
    host.setAttribute("role", "img");
    host.setAttribute("aria-label", label);
    box.append(host);
    return { box, host };
  }

  function lineData(times, values) {
    return times.map((time, i) => (values[i] === null || values[i] === undefined ? { time } : { time, value: values[i] }));
  }

  function addLine(chart, values, options, pane = 0) {
    const line = chart.addSeries(LightweightCharts.LineSeries, { lineWidth: 1, priceLineVisible: false, lastValueVisible: false, ...options }, pane);
    line.setData(lineData(extended.dailyTimes, values));
  }

  function tools(entry, box) {
    const bar = el("div", "chart-tools");
    const ranges = el("div", "segmented");
    for (const [label, days] of [["1M", 30], ["6M", 182], ["1Y", 365], ["All", 0]]) {
      const button = el("button", "button small", label);
      button.type = "button";
      button.addEventListener("click", () => {
        const scale = entry.chart.timeScale();
        const times = chartData.times;
        if (!days) return scale.fitContent();
        const last = times[times.length - 1];
        scale.setVisibleRange({ from: last - days * 86400, to: last });
      });
      ranges.append(button);
    }
    const log = el("button", "button small", "Log scale");
    log.type = "button";
    log.addEventListener("click", () => {
      entry.log = !entry.log;
      log.setAttribute("aria-pressed", String(entry.log));
      entry.chart.priceScale("right", 0).applyOptions({ mode: entry.log ? LightweightCharts.PriceScaleMode.Logarithmic : LightweightCharts.PriceScaleMode.Normal });
    });
    const fullscreen = el("button", "button small", "Fullscreen");
    fullscreen.type = "button";
    fullscreen.addEventListener("click", () => (document.fullscreenElement ? document.exitFullscreen() : box.requestFullscreen()));
    bar.append(ranges, log, fullscreen);
    return bar;
  }

  // Equity and the underwater curve, under candles with fills when they were requested.
  function mainChart(chart) {
    const times = chartData.times;
    const series = (type, options, pane) => chart.addSeries(type, { priceLineVisible: false, lineWidth: 1, ...options }, pane);
    let pane = 0;
    if (chartData.showCandles) {
      const candles = series(LightweightCharts.CandlestickSeries, { ...candleColors(), priceFormat });
      candles.setData(times.map((time, i) => ({ time, open: chartData.candles[i][0], high: chartData.candles[i][1], low: chartData.candles[i][2], close: chartData.candles[i][3] })));
      Object.entries(chartData.overlays).forEach(([name, values], index) => {
        const line = series(LightweightCharts.LineSeries, { color: seriesColor(index + 1), lastValueVisible: false, title: name });
        line.setData(lineData(times, values));
      });
      LightweightCharts.createSeriesMarkers(candles, chartData.markers);
      chart.addPane();
      pane = 1;
    }
    const equity = series(LightweightCharts.AreaSeries, { lineColor: seriesColor(0), topColor: alpha(seriesColor(0), 0.25), bottomColor: "transparent", priceFormat: wholeFormat, title: "Equity" }, pane);
    equity.setData(times.map((time, i) => ({ time, value: chartData.equity[i] })));
    chart.addPane();
    const negative = token("negative");
    const drawdown = series(LightweightCharts.AreaSeries, { lineColor: negative, topColor: "transparent", bottomColor: alpha(negative, 0.3), invertFilledArea: true, priceFormat: percentFormat, title: "Underwater" }, pane + 1);
    drawdown.setData(times.map((time, i) => ({ time, value: chartData.drawdown[i] })));
    chart.panes()[pane + 1].setStretchFactor(0.4);
    if (chartData.showCandles) chart.panes()[0].setStretchFactor(3);
    chart.subscribeCrosshairMove(param => showBar(indices.get(param.time)));
  }

  const indices = new Map(chartData.times.map((time, index) => [time, index]));
  const info = el("pre", "chart-info");

  function showBar(index = chartData.times.length - 1) {
    const date = new Date(chartData.times[index] * 1000).toISOString().slice(0, 16).replace("T", " ");
    const lines = [date];
    if (chartData.showCandles) {
      const [open, high, low, close] = chartData.candles[index];
      const price = priceFormat.formatter;
      lines.push(`O ${price(open)}  H ${price(high)}  L ${price(low)}  C ${price(close)}`);
    }
    lines.push(`Equity ${wholeFormat.formatter(chartData.equity[index])}   Underwater ${chartData.drawdown[index].toFixed(2)}%`);
    info.textContent = [...lines, ...(chartData.fills[String(chartData.times[index])] || [])].join("\n");
  }

  function add(parent, child) {
    parent.append(child);
    return child;
  }

  function addPanel(parent, title, build, options) {
    const { section, body } = panel(title, { level: 3, ...options });
    build(body);
    return add(parent, section);
  }

  function reportSection(id, title) {
    const section = el("section", "report-section");
    section.id = `section-${id}`;
    section.setAttribute("aria-labelledby", `${id}-title`);
    const heading = el("h2", "", title);
    heading.id = `${id}-title`;
    section.append(heading);
    return section;
  }

  function addCharts(parent) {
    const mini = (title, build, { log = false, className = "" } = {}) => {
      const { box, host } = chartBox(className, title);
      mountChart(host, build, { log });
      return box;
    };
    const rolling = [
      ["Rolling Sharpe", "sharpe", false],
      ["Rolling Sortino", "sortino", false],
      ["Rolling volatility", "volatility", true],
      ["Rolling beta", "beta", false],
    ].filter(([, key]) => extended.rolling[key].some(value => value !== null));
    if (rolling.length) {
      const section = add(parent, reportSection("rolling", "Rolling"));
      addPanel(section, "Rolling analysis", body => {
        const grid = add(body, el("div", "grid-4"));
        for (const [title, key, isPercent] of rolling) {
          const cell = add(grid, el("div"));
          cell.append(el("h4", "", title), mini(title, chart => addLine(chart, extended.rolling[key].map(v => (isPercent && v !== null ? v * 100 : v)), {
            color: seriesColor(0), lineWidth: 2, title: title.replace("Rolling ", ""), ...(isPercent ? { priceFormat: percentFormat } : {}),
          }), { className: "short" }));
        }
      }, { hint: "126 sessions" });
    }
    const section = add(parent, reportSection("distribution", "Distribution"));
    const grid = add(section, el("div", "grid-2"));
    addPanel(grid, "Cumulative log returns", body => body.append(mini("Cumulative log returns", chart => {
      addLine(chart, extended.logReturns.strategy, { color: seriesColor(0), lineWidth: 2, title: "Strategy" });
      addLine(chart, extended.logReturns.benchmark, { color: token("muted"), title: "Benchmark" });
    })));
    const matched = extended.volatilityMatched;
    if (matched.benchmark.length) {
      addPanel(grid, "Volatility-matched returns", body => body.append(mini("Volatility-matched returns", chart => {
        addLine(chart, matched.strategy, { priceFormat: wholeFormat, color: seriesColor(0), lineWidth: 2, title: "Strategy" });
        addLine(chart, matched.benchmark, { priceFormat: wholeFormat, color: token("muted"), title: "Benchmark" });
        addLine(chart, matched.matched, { priceFormat: wholeFormat, color: seriesColor(3), title: "Volatility matched" });
      })));
    }
    addPanel(grid, "Daily return distribution", body => body.append(distribution(extended.distributions.daily, "Daily return distribution")));
    addPanel(grid, "Monthly return histogram", body => body.append(distribution(extended.distributions.monthly, "Monthly return histogram")));
  }

  function render() {
    document.getElementById("report-title").textContent = report.title;
    document.getElementById("report-subtitle").textContent = report.subtitle;

    const overview = add(content, reportSection("overview", "Overview"));
    const overviewBody = add(overview, el("div", "stack loose"));
    add(overviewBody, cards(report.cards, { lead: true }));
    const title = chartData.showCandles ? "Price, fills, equity and underwater" : "Equity and underwater";
    const { section, body } = panel(title, { level: 3 });
    const { box, host } = chartBox("tall", title);
    const entry = mountChart(host, mainChart);
    body.append(tools(entry, box), info, box);
    showBar();
    add(overviewBody, section);

    const statisticsSection = add(content, reportSection("statistics", "Statistics"));
    const statistics = add(statisticsSection, el("div", "grid-2"));
    addPanel(statistics, "Account", body => body.append(stats(report.overview)));
    if (report.benchmark.length) addPanel(statistics, "Versus buy & hold", body => body.append(stats(report.benchmark)));
    const folds = add(statisticsSection, el("div", "folds"));
    for (const section of report.sections) {
      addPanel(folds, section.title, body => body.append(stats(section.rows)), { hint: `${section.rows.length} figures` });
    }

    const calendar = add(content, reportSection("calendar", "Calendar"));
    const calendarBody = add(calendar, el("div", "stack loose"));
    if (report.monthly.annual.length) addPanel(calendarBody, "Monthly account returns", body => body.append(monthlyGrid(report.monthly)));
    if (report.monthlyPoints.annual.length) addPanel(calendarBody, "Monthly closed-trade points", body => body.append(monthlyGrid(report.monthlyPoints, true)));

    const tables = add(calendarBody, el("div", "grid-2"));
    const hasBenchmark = extended.eoy.some(row => row.benchmark !== null);
    addPanel(tables, "Yearly performance", body => body.append(dataTable(
      hasBenchmark ? ["Year", "Strategy", "Profit", "Benchmark", "Multiplier", "Won"] : ["Year", "Strategy", "Profit"],
      extended.eoy.map(row => (hasBenchmark
        ? [row.year, percent(row.strategy), money(row.profit), percent(row.benchmark ?? 0), `${(row.multiplier ?? 0).toFixed(2)}×`, row.won ? "Yes" : "No"]
        : [row.year, percent(row.strategy), money(row.profit)])),
      [false, true, true, true, true, false],
    )));
    if (extended.worstDrawdowns.length) {
      addPanel(tables, "Ten worst drawdowns", body => body.append(dataTable(
        ["Started", "Trough", "Recovered", "Drawdown", "Days"],
        extended.worstDrawdowns.map(row => [row.start, row.trough, row.recovered, percent(row.depth), row.days]),
        [false, false, false, true, true],
      )));
    }

    addCharts(content);
    add(content, el("p", "muted", report.footer));
  }

  themeSwitch(document.getElementById("theme-toggle"), () => mounted.forEach(draw));
  render();
  mounted.forEach(draw);
})();
