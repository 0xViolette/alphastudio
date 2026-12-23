// The exported Monte Carlo report. Styling, components and the charts come from
// ui/design/ (inlined ahead of this script by analytics/page.py): el, lakhs, pct,
// fanChart, histogram, riskReturn, autocorrelation, sensitivity, themeSwitch.
(() => {
  "use strict";

  const mc = JSON.parse(document.getElementById("mc-data").textContent);

  function toneClass(text) {
    if (typeof text !== "string") return "";
    const compact = text.replace(/,/g, "").trim();
    if (compact.includes("…")) return "";
    if (/^[+]?\d/.test(compact) && compact.startsWith("+")) return "positive";
    if (/^[-−]\d/.test(compact)) return "negative";
    return "";
  }

  // ---------------------------------------------------------------------
  // Content

  function renderHero() {
    document.getElementById("mc-title").textContent = mc.title;
    document.getElementById("mc-subtitle").textContent = mc.subtitle;
    const chips = document.getElementById("mc-meta");
    for (const item of mc.meta) {
      const chip = el("span", "chip");
      if (item.label) {
        const label = el("strong", "", item.label);
        chip.appendChild(label);
        chip.appendChild(document.createTextNode(` ${item.value}`));
      } else {
        chip.textContent = item.value;
      }
      chips.appendChild(chip);
    }
  }

  function renderCards() {
    const container = document.getElementById("cards");
    for (const card of mc.cards) {
      const item = el("article", "card");
      item.appendChild(el("div", "card-label", card.label));
      item.appendChild(el("div", `card-value ${card.tone || ""}`, card.value));
      item.appendChild(el("div", "card-note", card.note));
      container.appendChild(item);
    }
  }

  function renderVerdict() {
    const badge = document.getElementById("verdict-badge");
    badge.textContent = mc.verdict.label;
    badge.classList.add(mc.verdict.tone || "neutral");
    document.getElementById("verdict-text").textContent = mc.verdict.text;
    const container = document.getElementById("insights");
    for (const insight of mc.insights) {
      const item = el("article", `insight ${insight.tone || "neutral"}`);
      item.appendChild(el("h3", "", insight.title));
      item.appendChild(el("p", "", insight.text));
      container.appendChild(item);
    }
  }

  function renderOverview() {
    const table = document.getElementById("overview");
    const body = el("tbody");
    for (const row of mc.overview) {
      const tr = el("tr");
      tr.appendChild(el("th", "", row.label));
      tr.appendChild(el("td", `num ${toneClass(row.value)}`, row.value));
      tr.appendChild(el("td", "note", row.note));
      body.appendChild(tr);
    }
    table.replaceChildren(body);
  }

  function renderTable(id, spec) {
    const table = document.getElementById(id);
    if (!table || !spec) return;
    const head = el("thead");
    const headRow = el("tr");
    const numeric = index => index > 0 && !(spec.align && spec.align[index] === "text");
    spec.columns.forEach((column, index) => {
      headRow.appendChild(el("th", numeric(index) ? "num" : "", column));
    });
    head.appendChild(headRow);
    const body = el("tbody");
    for (const row of spec.rows) {
      const tr = el("tr");
      row.forEach((value, index) => {
        const cell = el(index === 0 ? "th" : "td", numeric(index) ? "num" : "", value);
        if (index > 0) {
          const tone = toneClass(value);
          if (tone) cell.classList.add(tone);
        }
        tr.appendChild(cell);
      });
      body.appendChild(tr);
    }
    table.replaceChildren(head, body);
  }

  function renderRiskLadder() {
    const container = document.getElementById("risk-ladder");
    const values = mc.probabilities.map(row => Number.isFinite(row.p) ? row.p : 0);
    const maximum = Math.max(...values, 5);
    for (const row of mc.probabilities) {
      const valid = Number.isFinite(row.p);
      const favourable = row.tone === "positive";
      let tone = "neutral";
      if (valid && favourable) {
        tone = row.p >= 95 ? "positive" : row.p >= 80 ? "warn" : "negative";
      } else if (valid) {
        tone = row.p <= 0 ? "positive" : row.p < 1 ? "warn" : row.tone || "neutral";
      }
      const wrapper = el("div", "ladder");
      const label = el("span", "", row.label);
      const value = el("span", `num ${tone}`);
      value.appendChild(document.createTextNode(valid ? `${row.p.toFixed(2)}%` : "—"));
      value.appendChild(el("span", "muted", Number.isFinite(row.se) ? ` ±${row.se.toFixed(2)}` : ""));
      const bar = el("div", "ladder-bar");
      const fill = el("i", tone);
      fill.style.width = valid ? `${Math.min(100, row.p / maximum * 100)}%` : "0%";
      bar.appendChild(fill);
      wrapper.append(label, value, bar);
      container.appendChild(wrapper);
    }
  }

  function renderRuinProfile() {
    const container = document.getElementById("ruin-profile");
    if (!container || !mc.ruin) return;
    const head = el("div", "ruin-head");
    head.appendChild(el("span", "ruin-title", "Risk of ruin"));
    head.appendChild(el("span", "ruin-hint", "ever below threshold"));
    container.appendChild(head);
    const grid = el("div", "ruin-grid");
    for (const row of mc.ruin.thresholds) {
      const tone = row.p > 1 ? "negative" : row.p > 0 ? "warn" : "positive";
      const cell = el("div", "ruin-cell");
      cell.appendChild(el("div", "ruin-label", `Equity < ${row.label}`));
      cell.appendChild(el("div", `ruin-value ${tone}`, `${row.p.toFixed(2)}%`));
      cell.appendChild(el("div", "ruin-se", `±${row.se.toFixed(2)} pp`));
      grid.appendChild(cell);
    }
    container.appendChild(grid);
    const foot = el("p", "ruin-foot");
    foot.textContent = (
      `Worst simulated minimum equity ${mc.ruin.worst_min_equity.toFixed(1)}% of initial; `
      + `median ${mc.ruin.median_min_equity.toFixed(1)}%. Measured on the mark-to-market path, `
      + "not just the terminal balance."
    );
    container.appendChild(foot);
  }

  function renderMethod() {
    const methodology = document.getElementById("methodology");
    for (const item of mc.methodology) methodology.appendChild(el("li", "", item));
    const caveats = document.getElementById("caveats");
    for (const item of mc.caveats) caveats.appendChild(el("li", "", item));
    const timings = document.getElementById("timings");
    const labels = {
      backtest: "backtest",
      primary: "primary simulation",
      fan: "fan + samples",
      distributions: "distributions",
      sensitivity: "cross-checks",
      trades: "closed trades",
      report: "HTML build",
      total: "total",
    };
    for (const [key, value] of Object.entries(mc.timings)) {
      const chip = el("span", "timing");
      chip.appendChild(el("strong", "", labels[key] || key));
      chip.appendChild(document.createTextNode(` ${value.toFixed(2)}s`));
      timings.appendChild(chip);
    }
    document.getElementById("cache-note").textContent = mc.cache;
    const deltas = Object.values(mc.validation).filter(value => value !== null);
    const maxDelta = deltas.length ? Math.max(...deltas.map(Math.abs)) : null;
    document.getElementById("validation-note").textContent = maxDelta === null
      ? "Base-path replication unavailable."
      : `Base-path metric replication: max |Δ| = ${maxDelta.toExponential(1)} against the analytics report.`;
  }

  // ---------------------------------------------------------------------
  // Charts

  const ratio = value => value.toFixed(2);
  const HISTOGRAMS = [
    ["chart-cagr", "cagr", "CAGR distribution", pct, ""],
    ["chart-maxdd", "max_dd_pct", "Max drawdown distribution", pct, ""],
    ["chart-sharpe", "sharpe", "Sharpe distribution", ratio, "short"],
    ["chart-sortino", "sortino", "Sortino distribution", ratio, "short"],
    ["chart-calmar", "calmar", "Calmar distribution", ratio, "short"],
    ["chart-vol", "vol", "Annualized volatility distribution", pct, "short"],
  ];
  let removers = [];

  // Each chart the run has data for, into its element; drawn again on a theme switch.
  function drawCharts() {
    removers.forEach(remove => remove());
    const lib = LightweightCharts;
    const charts = [
      ["chart-fan", mc.fan, figure => fanChart(lib, figure, {
        label: "Simulated equity percentile fan", dates: mc.fan.dates, fan: mc.fan.equity, tone: "accent", format: lakhs,
        samples: { dates: mc.fan.sample_dates, series: mc.fan.samples },
      })],
      ["chart-underwater", mc.fan, figure => fanChart(lib, figure, {
        label: "Simulated underwater percentile fan", dates: mc.fan.dates, fan: mc.fan.underwater, tone: "negative", format: pct,
        size: "", thresholds: [-10, -20, -30],
      })],
      ...HISTOGRAMS.map(([id, key, label, format, size]) => {
        const dist = mc.distributions[key];
        return [id, dist?.centers.length, figure => histogram(lib, figure, { label, dist, format, size })];
      }),
      ["chart-scatter", mc.scatter, figure => riskReturn(lib, figure, { label: "Risk-return cloud: max drawdown against CAGR", scatter: mc.scatter })],
      ["chart-acf", mc.acf?.lags.length, figure => autocorrelation(lib, figure, { label: "Autocorrelation of daily returns", acf: mc.acf })],
      ["chart-sens-cagr", mc.bar_sensitivity.length, figure => sensitivity(lib, figure, {
        label: "CAGR by block length", rows: mc.bar_sensitivity, pick: row => row.cagr, actual: mc.distributions.cagr.actual,
      })],
      ["chart-sens-dd", mc.bar_sensitivity.length, figure => sensitivity(lib, figure, {
        label: "Max drawdown by block length", rows: mc.bar_sensitivity, pick: row => row.drawdown, actual: mc.distributions.max_dd_pct.actual,
      })],
    ];
    removers = charts.filter(([, data]) => data).map(([id, , draw]) => draw(document.getElementById(id)));
  }

  renderHero();
  renderCards();
  renderVerdict();
  renderOverview();
  renderTable("table-distribution", mc.tables.distribution);
  renderTable("table-probability", mc.tables.probability);
  renderTable("table-bar-sensitivity", mc.tables.bar_sensitivity);
  renderTable("table-daily-sensitivity", mc.tables.daily_sensitivity);
  renderTable("table-horizons", mc.tables.horizons);
  renderTable("table-trades", mc.tables.trades);
  renderRiskLadder();
  renderRuinProfile();
  renderMethod();

  themeSwitch(document.getElementById("theme-toggle"), drawCharts);
})();
