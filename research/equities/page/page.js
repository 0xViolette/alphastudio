// The report on share portfolios. Styling and components come from ui/design/, inlined ahead of this script:
// el, panel, dataTable, monthlyGrid, percent, scrollable, svg, token, chartOptions, seriesColor, themeSwitch.
(() => {
  const data = JSON.parse(document.getElementById("data").textContent);
  const PERIODS = { design: "2006–2015", check: "2016–2020", accounts: "Jul 2015–2020", before: "2006–2020", sealed: "2021–2026", whole: "2006–2026" };
  const SHARES = "All eligible shares";
  const has = period => period in data.periods;
  const at = id => document.getElementById(id);
  const pc = (x, digits = 1) => (x === null || x === undefined ? "–" : percent(x, digits).replace("-", "−"));
  /** A gain or loss against something: signed and coloured. */
  const signed = (x, digits = 1) => ({ text: `${x > 0 ? "+" : ""}${pc(x, digits)}`, tone: tone(x) });
  const num = (x, digits = 2) => (x === null || x === undefined ? "–" : (Number(x.toFixed(digits)) + 0).toFixed(digits).replace("-", "−")); // + 0 makes a zero of -0
  const day = iso => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  /** The periods that decide: those of prices, or of accounts where a portfolio needs them. */
  const deciding = found => ("design" in found ? ["design", "check", "sealed"] : ["accounts", "sealed"]).filter(p => p in found);
  const redraws = [];

  // ---- controls

  function segmented(host, choices, chosen, pick) {
    const row = el("div", "segmented");
    row.setAttribute("role", "group");
    const buttons = choices.map(([key, label]) => {
      const button = el("button", "button small", label);
      button.type = "button";
      button.addEventListener("click", () => show(key));
      row.append(button);
      return [key, button];
    });
    const show = key => {
      for (const [own, button] of buttons) button.setAttribute("aria-pressed", String(own === key));
      pick(key);
    };
    host.append(row);
    show(chosen);
  }

  function select(host, label, groups, chosen, pick) {
    const box = el("select");
    box.setAttribute("aria-label", label);
    for (const [title, names] of groups) {
      const group = title ? el("optgroup") : box;
      if (title) group.label = title;
      for (const name of names) group.append(new Option(name, name));
      if (title) box.append(group);
    }
    box.value = chosen;
    box.addEventListener("change", () => pick(box.value));
    host.append(box);
    pick(chosen);
    return box;
  }

  // ---- tables: rows of { label, cells, group, base, open }; a cell is its text, or { text, tone }

  function table(headers, rows) {
    const wrap = scrollable(el("div", "table-scroll"));
    const node = el("table");
    const head = el("tr");
    headers.forEach((header, i) => head.append(el("th", i ? "num" : "", header)));
    const thead = el("thead");
    thead.append(head);
    const body = el("tbody");
    for (const row of rows) {
      const tr = el("tr", row.group ? "group" : row.base ? "base" : "");
      const name = el("th", "", row.label ?? row.group);
      if (row.group) name.colSpan = headers.length;
      tr.append(name);
      for (const cell of row.cells ?? []) tr.append(el("td", `num ${cell.tone ?? ""}`, cell.text ?? cell));
      if (row.open) {
        tr.classList.add("clickable");
        tr.addEventListener("click", row.open);
      }
      body.append(tr);
    }
    node.append(thead, body);
    wrap.append(node);
    return wrap;
  }

  // ---- charts over time

  function timeChart(host, label, lines, { size = "", log = false, format = v => v.toFixed(2), falls = false, start = 0 } = {}) {
    const weeks = data.weeks.slice(start);
    lines = lines.map(line => ({ ...line, values: line.values.slice(start) }));
    const legend = el("div", "legend");
    const items = lines.map(line => {
      const item = el("span", "legend-item", line.name);
      const swatch = el("i");
      const value = el("span", "legend-value");
      item.prepend(swatch);
      item.append(value);
      legend.append(item);
      return { swatch, value };
    });
    const chartHost = el("div", `chart ${size}`);
    chartHost.setAttribute("role", "img");
    chartHost.setAttribute("aria-label", label);
    host.replaceChildren(legend, chartHost);
    let chart;
    const draw = () => {
      chart?.remove();
      chart = LightweightCharts.createChart(chartHost, chartOptions({
        handleScroll: { mouseWheel: false, vertTouchDrag: false }, handleScale: { mouseWheel: false },
        timeScale: { timeVisible: false },
      }));
      const add = (values, color, pane, own) => {
        const series = chart.addSeries(LightweightCharts.LineSeries, {
          color, lineWidth: 2, priceLineVisible: false, lastValueVisible: false,
          priceFormat: { type: "custom", minMove: 0.0001, formatter: own },
        }, pane);
        series.setData(weeks.map((time, i) => (values[i] === null ? { time } : { time, value: values[i] })));
      };
      lines.forEach((line, i) => {
        const color = token(line.color);
        items[i].swatch.style.background = color;
        add(line.values, color, 0, format);
        if (falls) add(fallen(line.values), color, 1, v => pc(v, 0));
      });
      if (log) chart.priceScale("right", 0).applyOptions({ mode: LightweightCharts.PriceScaleMode.Logarithmic });
      if (falls) chart.panes()[1].setStretchFactor(0.45);
      const say = index => lines.forEach((line, i) => (items[i].value.textContent = line.values[index] === null || line.values[index] === undefined ? "" : format(line.values[index])));
      say(weeks.length - 1);
      chart.subscribeCrosshairMove(param => say(param.time ? weeks.indexOf(param.time) : weeks.length - 1));
      chart.timeScale().fitContent();
    };
    draw();
    return draw;
  }

  function fallen(values) {
    let peak = 0;
    return values.map(value => (value === null ? null : value / (peak = Math.max(peak, value)) - 1));
  }

  // ---- small drawings

  const plot = (width, height, label) => svg("svg", { class: "plot", viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": label });

  /** Bars from a common zero, each with its value; [names] below them. */
  function bars(values, names, label) {
    const [width, height, top, bottom] = [320, 170, 18, 22];
    const node = plot(width, height, label);
    const high = Math.max(...values, 0.01), low = Math.min(...values, 0);
    const y = v => top + ((high - v) / (high - low)) * (height - top - bottom - 14);
    const step = width / values.length;
    values.forEach((value, i) => {
      const bar = svg("rect", { x: i * step + 8, width: step - 16, y: Math.min(y(value), y(0)), height: Math.max(Math.abs(y(value) - y(0)), 1), rx: 3, fill: "var(--series-2)" });
      bar.append(svg("title", {}, `${names[i]}: ${pc(value)} a year`));
      node.append(bar, svg("text", { class: "value", x: (i + 0.5) * step, y: value >= 0 ? y(value) - 5 : y(value) + 13, "text-anchor": "middle" }, pc(value, 0)),
        svg("text", { x: (i + 0.5) * step, y: height - 4, "text-anchor": "middle" }, names[i]));
    });
    node.append(svg("line", { x1: 0, x2: width, y1: y(0), y2: y(0), stroke: "currentColor", opacity: 0.4 }));
    return node;
  }

  /** One or more curves over evenly spaced numbers, with a hover readout. */
  function curves(series, { label, x, xName, format, height = 190, marks = [] }) {
    const [width, left, right, top, bottom] = [560, 44, 12, 12, 30];
    const node = plot(width, height, label);
    const all = series.flatMap(s => s.values).filter(v => v !== null);
    const high = Math.max(...all, 0), low = Math.min(...all, 0);
    const px = i => left + (i / (x.length - 1)) * (width - left - right);
    const py = v => top + ((high - v) / (high - low || 1)) * (height - top - bottom);
    for (let i = 0; i <= 3; i += 1) {
      const v = low + ((high - low) * i) / 3;
      node.append(svg("line", { x1: left, x2: width - right, y1: py(v), y2: py(v), stroke: "var(--grid)" }),
        svg("text", { x: left - 6, y: py(v) + 4, "text-anchor": "end" }, format(v)));
    }
    if (low < 0) node.append(svg("line", { x1: left, x2: width - right, y1: py(0), y2: py(0), stroke: "currentColor", opacity: 0.5 }));
    const ticks = Math.min(6, x.length);
    for (let k = 0; k < ticks; k += 1) {
      const i = Math.round((k * (x.length - 1)) / (ticks - 1));
      node.append(svg("text", { x: px(i), y: height - 14, "text-anchor": "middle" }, String(x[i])));
    }
    node.append(svg("text", { x: (left + width - right) / 2, y: height - 1, "text-anchor": "middle" }, xName));
    for (const mark of marks) node.append(svg("line", { x1: px(mark), x2: px(mark), y1: top, y2: height - bottom, stroke: "currentColor", opacity: 0.35, "stroke-dasharray": "3 3" }));
    for (const s of series) node.append(svg("path", { d: s.values.map((v, i) => `${i ? "L" : "M"}${px(i).toFixed(1)},${py(v).toFixed(1)}`).join(""), fill: "none", stroke: `var(--${s.color})`, "stroke-width": 2, "stroke-linejoin": "round" }));
    const line = svg("line", { y1: top, y2: height - bottom, stroke: "currentColor", opacity: 0 });
    node.append(line);
    const readout = el("p", "chart-readout", " ");
    node.addEventListener("pointermove", event => {
      const box = node.getBoundingClientRect();
      const i = Math.max(0, Math.min(x.length - 1, Math.round((((event.clientX - box.left) / box.width) * width - left) / (width - left - right) * (x.length - 1))));
      line.setAttribute("x1", px(i));
      line.setAttribute("x2", px(i));
      line.setAttribute("opacity", 0.5);
      readout.textContent = `${x[i]} ${xName}: ${series.map(s => `${s.name} ${format(s.values[i])}`).join(", ")}`;
    });
    node.addEventListener("pointerleave", () => {
      line.setAttribute("opacity", 0);
      readout.textContent = " ";
    });
    const wrap = el("div");
    if (series.length > 1) wrap.append(key(series));
    wrap.append(node, readout);
    return wrap;
  }

  function key(series) {
    const legend = el("div", "legend");
    for (const s of series) {
      const item = el("span", "legend-item", s.name);
      const swatch = el("i");
      swatch.style.background = `var(--${s.color})`;
      item.prepend(swatch);
      legend.append(item);
    }
    return legend;
  }

  /** How often luck gave each return, and where the portfolio stands. */
  function luck(found, value, label) {
    const [width, height, bottom, top] = [560, 190, 30, 24];
    const node = plot(width, height, label);
    const low = Math.min(found.low, value) - 0.01, high = Math.max(found.high, value) + 0.01;
    const px = v => ((v - low) / (high - low)) * (width - 40) + 20;
    const most = Math.max(...found.count), step = (found.high - found.low) / found.count.length;
    found.count.forEach((count, i) => {
      const from = px(found.low + i * step), tall = (count / most) * (height - top - bottom);
      const bar = svg("rect", { x: from + 1, width: Math.max(px(found.low + (i + 1) * step) - from - 2, 1), y: height - bottom - tall, height: tall, rx: 2, fill: "var(--series-2)", opacity: 0.75 });
      bar.append(svg("title", {}, `${count} portfolios near ${pc(found.low + (i + 0.5) * step)} a year`));
      node.append(bar);
    });
    const near = px(value) > width - 120;
    node.append(svg("line", { x1: 20, x2: width - 20, y1: height - bottom, y2: height - bottom, stroke: "currentColor", opacity: 0.4 }),
      svg("line", { x1: px(value), x2: px(value), y1: top - 8, y2: height - bottom, stroke: "var(--strong)", "stroke-width": 2 }),
      svg("text", { class: "value", x: px(value) + (near ? -6 : 6), y: top, "text-anchor": near ? "end" : "start" }, `this portfolio ${pc(value)}`));
    for (let k = 0; k <= 4; k += 1) {
      const v = low + ((high - low) * k) / 4;
      node.append(svg("text", { x: px(v), y: height - 14, "text-anchor": "middle" }, pc(v, 0)));
    }
    node.append(svg("text", { x: width / 2, y: height - 1, "text-anchor": "middle" }, "net return a year"));
    return node;
  }

  const titled = (title, node, note) => {
    const box = el("div");
    box.append(el("h4", "figure-title", title), node);
    if (note) box.append(el("p", "figure-note", note));
    return box;
  };

  // ---- the answer

  function targets() {
    const own = data.signals.Momentum.portfolio, both = data.mix["Momentum, net, NIFTY futures"];
    const row = (label, x) => ({ label, cells: [pc(x.cagr), num(x.sharpe), pc(x.drawdown, 0)] });
    at("answer-targets").replaceChildren(table(["", "Return a year", "Sharpe", "Worst fall"], [
      { label: "Your target", base: true, cells: ["15 to 20%", "over 1.2", "under 20%"] },
      ...deciding(own).map(p => row(`Momentum, ${PERIODS[p]}`, own[p])),
      ...(both ? [row("Momentum and chandelier, 2010–2026", both.mixes["40%"])] : [])]));
  }

  // ---- the portfolios beside each other

  const controls = Object.keys(data.signals).filter(name => data.signals[name].family === "Control");
  const singles = Object.keys(data.signals).filter(name => !["Family", "Control"].includes(data.signals[name].family));
  const mixes = data.strategies.filter(name => !data.families.includes(name));

  /** Everything measured of a portfolio, in views that each fit the page. */
  const MEASURES = {
    "Return and risk": [["Net return", x => pc(x.cagr)], ["Before costs", x => pc(x.gross_cagr)], ["Volatility", x => pc(x.volatility)], ["Sharpe", x => num(x.sharpe)],
      ["Sortino", x => num(x.sortino)], ["Worst fall", x => pc(x.drawdown, 0)], ["Calmar", x => num(x.calmar)], ["Months won", x => pc(x.months_won, 0)]],
    "Against others": [["Ahead of all shares", x => signed(x.against_universe?.ahead)], ["Ahead of NIFTY 500", x => signed(x.against_market?.ahead)], ["Information ratio", x => num(x.against_market?.information_ratio)],
      ["Beta to NIFTY 50", x => num(x.against_nifty?.beta)], ["Unexplained", x => signed(x.alpha?.alpha)], ["t", x => num(x.alpha?.alpha_t, 1)]],
    "Trading": [["Costs a year", x => pc(x.cost)], ["Turnover a year", x => num(x.turnover, 1)], ["Sessions held", x => num(x.held_sessions, 0)], ["Shares", x => num(x.shares, 0)]],
  };

  function comparison(period, view) {
    const rows = [];
    const add = (group, names, of) => {
      const known = names.filter(name => of(name)?.[period]);
      if (known.length) rows.push({ group }, ...known.map(name => ({ label: name, cells: MEASURES[view].map(([, measure]) => measure(of(name)[period])) })));
    };
    add("Families: the average rank over all of a family's signals", data.families, name => data.signals[name].portfolio);
    add("Families together", mixes, name => data.signals[name].portfolio);
    add("The same, with NIFTY futures sold against them", [...data.families, ...mixes], name => Object.fromEntries(Object.entries(data.signals[name].portfolio).map(([p, x]) => [p, { ...x.hedged, alpha: x.hedged }])));
    add("Controls, not candidates", controls, name => data.signals[name].portfolio);
    add("To compare with", [SHARES], () => data.universe);
    add("Indices with dividends", Object.keys(data.indices), name => data.indices[name]);
    return table(["Portfolio", ...MEASURES[view].map(([label]) => label)], rows);
  }

  function compare() {
    const shown = ["design", "check", "accounts", "sealed", "whole"].filter(has);
    let period = has("sealed") ? "sealed" : shown.at(-1), view = "Return and risk";
    const draw = () => at("compare-table").replaceChildren(comparison(period, view));
    segmented(at("compare-controls"), shown.map(p => [p, PERIODS[p]]), period, chosen => { period = chosen; draw(); });
    segmented(at("compare-controls"), Object.keys(MEASURES).map(v => [v, v]), view, chosen => { view = chosen; draw(); });
  }

  // ---- one portfolio: growth, falls, months, years

  function single() {
    const names = [["Families", data.families], ["Together", mixes], ["Controls", controls]].filter(([, n]) => n.length);
    let draw = () => {};
    redraws.push(() => draw());
    select(at("one-controls"), "Portfolio", names, data.families[0], name => {
      const start = data.lines[name].findIndex(value => value !== null);
      const line = (label, color, own = label) => ({ name: label, color, values: data.lines[own].map(v => v / data.lines[own][start]) });
      draw = timeChart(at("one-chart"), `Growth and falls of ${name}`, [
        line(name, "series-1"), line("hedged", "series-2", `${name}, hedged`), line(SHARES, "series-3"), line("NIFTY 500", "series-4"),
      ], { size: "large", log: true, falls: true, start, format: v => `₹${v.toFixed(2)}` });
      at("one-months").replaceChildren(monthlyGrid(data.calendars[name]));
      const year = Object.fromEntries([name, `${name}, hedged`, SHARES, "NIFTY 50", "NIFTY 500"].map(n => [n, new Map(data.calendars[n].annual.map(y => [y.year, y.value]))]));
      const columns = Object.keys(year);
      at("one-years").replaceChildren(table(["Year", ...columns], data.calendars[name].annual.map(({ year: y }) => ({ label: String(y), cells: columns.map(c => signed(year[c].get(y))) }))));
    });
  }

  // ---- one factor at a time

  const FIFTHS = ["worst", "2nd", "3rd", "4th", "best"];
  let open = () => {};

  function overview() {
    const shown = ["design", "check", "accounts", "sealed"].filter(has);
    const cells = name => {
      const { spread, portfolio } = data.signals[name], last = portfolio[shown.at(-1)];
      return [...shown.flatMap(p => (spread[p] ? [pc(spread[p].spread), num(spread[p].spread_t, 1)] : ["", ""])), pc(last.cagr), signed(last.against_universe.ahead)];
    };
    const rows = [...data.families, "Control"].flatMap(family => [
      { group: family === "Control" ? "Controls" : family },
      ...(data.signals[family] ? [{ label: "all together", base: true, cells: cells(family), open: () => open(family) }] : []),
      ...Object.keys(data.signals).filter(n => data.signals[n].family === family).map(name => ({ label: name, cells: cells(name), open: () => open(name) }))]);
    at("factors-table").replaceChildren(table(["Signal", ...shown.flatMap(p => [PERIODS[p], "t"]), "30 best, net", "ahead"], rows));
  }

  function factor() {
    const groups = [["Families", data.families], ...data.families.map(f => [f, singles.filter(n => data.signals[n].family === f)]), ["Controls", controls]];
    let draw = () => {};
    redraws.push(() => draw());
    const box = select(at("factor-controls"), "Signal", groups, data.families[0], name => {
      const own = data.signals[name];
      const shown = deciding(own.spread);
      at("factor-fifths").replaceChildren(...shown.map(p => titled(PERIODS[p], bars(own.spread[p].fifths, FIFTHS, `${name}: return a year of each fifth, ${PERIODS[p]}`),
        `best less worst ${pc(own.spread[p].spread)} a year, t ${num(own.spread[p].spread_t, 1)}`)));
      at("factor-decay").replaceChildren(titled("Gain of the best fifth over the worst, by time since the ranking",
        curves([{ name, color: "series-2", values: own.decay }], { label: `${name}: decay`, x: own.decay.map((_, i) => i * 3 + 1), xName: "sessions", format: v => pc(v, 1) })));
      const host = el("div");
      at("factor-line").replaceChildren(titled("₹1 in the best fifth less the worst, before costs", host));
      draw = timeChart(host, `${name}: best less worst fifth`, [{ name, color: "series-2", values: own.line }], { size: "short", log: true, start: own.line.findIndex(value => value !== null) });
      const found = Object.entries(own.portfolio);
      at("factor-table").replaceChildren(table(["Its 30 best shares", ...found.map(([p]) => PERIODS[p])], Object.entries(MEASURES).flatMap(([group, all]) =>
        [{ group }, ...all.map(([label, measure]) => ({ label, cells: found.map(([, x]) => measure(x)) }))])));
    });
    open = name => {
      box.value = name;
      box.dispatchEvent(new Event("change"));
      at("factor").scrollIntoView({ behavior: "smooth", block: "start" });
    };
  }

  function matrix() {
    const { names, matrix: values } = data.correlation;
    const node = el("table", "matrix");
    const head = el("tr");
    head.append(el("th"), ...names.map((name, i) => {
      const th = el("th", "", i + 1);
      th.title = name;
      return th;
    }));
    const thead = el("thead");
    thead.append(head);
    const body = el("tbody");
    names.forEach((name, i) => {
      const tr = el("tr", data.families.includes(name) ? "family" : "");
      tr.append(el("th", "", `${name}  ${i + 1}`));
      values[i].forEach((value, j) => {
        const td = el("td", value === null || i === j ? "" : value > 0 ? "with" : "apart", value === null ? "·" : i === j ? "1" : num(value, 1));
        if (value !== null) td.style.setProperty("--heat", `${Math.round(Math.abs(value) * 75)}%`);
        td.title = `${name} and ${names[j]}: ${num(value)}`;
        tr.append(td);
      });
      body.append(tr);
    });
    node.append(thead, body);
    const wrap = scrollable(el("div", "table-scroll"));
    wrap.append(node);
    at("correlation-table").replaceChildren(wrap);
  }

  // ---- settings, costs, unseen years

  function settings() {
    const names = Object.keys(data.choices);
    if (!names.length) return;
    select(at("settings-controls"), "Portfolio", [["", names]], names[0], name => {
      const shown = deciding(data.choices[name].base);
      const row = (label, found) => ({ label, base: label === "base", cells: shown.flatMap(p => [pc(found[p].cagr), num(found[p].sharpe), pc(found[p].drawdown, 0)]) });
      at("settings-table").replaceChildren(table(["One change", ...shown.flatMap(p => [`${PERIODS[p]} net`, "Sharpe", "worst fall"])], [
        ...Object.entries(data.choices[name]).filter(([label]) => label !== "picked each January").map(([label, found]) => row(label, found)),
        { group: "To compare with" }, row(SHARES, data.universe)]));
      const picked = data.choices[name]["picked each January"];
      at("walk-table").replaceChildren(table([`${name}, ${picked.from} on`, "Net return", "Volatility", "Sharpe", "Worst fall"], [["picked", "Setting picked each January from what was known"], ["base", "Base setting, never changed"], ["best afterwards", "Best setting, known only afterwards"]]
        .map(([k, label]) => ({ label, cells: [pc(picked[k].cagr), pc(picked[k].volatility), num(picked[k].sharpe), pc(picked[k].drawdown)] }))),
        el("p", "figure-note", `Picks: ${Object.entries(picked.picks).map(([y, p]) => `${y} ${p}`).join(" · ")}`));
    });
  }

  function costs() {
    const shown = ["design", "check", "accounts", "sealed"].filter(has);
    segmented(at("cost-controls"), shown.map(p => [p, PERIODS[p]]), shown.at(-1), period => at("cost-families").replaceChildren(table(
      ["On ₹5 crore", "Before costs", "Costs a year", "Net return", "Turnover a year", "Sessions held"],
      [...data.families, ...mixes].filter(name => data.signals[name].portfolio[period]).map(name => {
        const x = data.signals[name].portfolio[period];
        return { label: name, cells: [pc(x.gross_cagr), pc(x.cost), pc(x.cagr), num(x.turnover, 1), num(x.held_sessions, 0)] };
      }))));
    const robust = Object.entries(data.robustness);
    if (robust.length) {
      const parts = ["taxes", "fees", "spread", "impact"];
      at("cost-parts").replaceChildren(table(["Cost a year", "Portfolio", ...parts.map(p => ({ taxes: "STT and stamp duty", fees: "Exchange, broker, GST", spread: "Half the spread", impact: "Impact" })[p]), "Sum"],
        robust.flatMap(([name, x]) => Object.entries(x["cost a year"]).map(([crore, found]) => {
          const p = deciding(found.taxes).at(-1), values = parts.map(part => found[part][p]);
          return { label: name, cells: [crore === "0.25" ? "₹25 lakh" : `₹${crore} crore`, ...values.map(v => pc(v, 2)), pc(values.reduce((a, b) => a + b, 0), 2)] };
        }))));
    }
  }

  // ---- is it real

  function robustness() {
    const names = Object.keys(data.robustness);
    if (!names.length) return;
    select(at("real-controls"), "Portfolio", [["", names]], names[0], name => {
      const x = data.robustness[name], own = data.signals[name].portfolio;
      const shown = deciding(x.random);
      at("real-luck").replaceChildren(...shown.map(p => titled(PERIODS[p], luck(x.histogram[p], own[p].cagr, `Random portfolios, ${PERIODS[p]}`), `beats ${pc(x.random[p].by_return, 0)} of 200 random portfolios by return, ${pc(x.random[p].by_sharpe, 0)} by Sharpe`)));
      const range = ([low, middle, high], f) => [f(low), f(middle), f(high)];
      at("real-bootstrap").replaceChildren(table(["If history had come in another order", "bad (5%)", "middle", "good (95%)"], shown.flatMap(p => [{ group: PERIODS[p] },
        { label: "Net return", cells: range(x.luck[p].cagr, pc) }, { label: "Ahead of all shares", cells: range(x.luck[p].ahead, signed) },
        { label: "Sharpe", cells: range(x.luck[p].sharpe, num) }, { label: "Worst fall", cells: range(x.luck[p].drawdown, pc) }, { label: "Chance of being ahead of all shares", cells: ["", pc(x.luck[p].chance_ahead, 0), ""] }])),
        el("p", "figure-note", `Chance that its Sharpe is more than the best of ${x.tried} worthless portfolios would show by luck: ${[...shown, "whole"].filter(p => p in x.skill).map(p => `${pc(x.skill[p], 0)} in ${PERIODS[p]}`).join(", ")}.`));
      const line = (label, found) => ({ label, cells: shown.flatMap(p => [pc(found[p].cagr), num(found[p].sharpe), signed(found[p].ahead)]) });
      const headers = first => [first, ...shown.flatMap(p => [`${PERIODS[p]} net`, "Sharpe", "ahead"])];
      at("real-without").replaceChildren(table(headers("Without"), [{ label: "Nothing left out", base: true, cells: shown.flatMap(p => [pc(own[p].cagr), num(own[p].sharpe), signed(own[p].against_universe.ahead)]) },
        { group: "Shares that earned the most, known only afterwards" }, ...Object.entries(x["without best"]).map(([n, f]) => line(n === "1" ? "the best one" : `the best ${n}`, f)),
        { group: "A sector" }, ...Object.entries(x["without sector"]).map(([n, f]) => line(n, f)),
        { group: "A harsher view of vanished shares" }, line("all of them worth nothing", x["all vanished shares worthless"])]));
      at("real-capacity").replaceChildren(table(headers("Money invested"), Object.entries(x["capacity, Rs crore"]).map(([n, f]) => line(n === "0.25" ? "₹25 lakh" : `₹${n} crore`, f))));
      const sides = ["portfolio", "hedged", "universe", "NIFTY 50"], titles = ["Portfolio", "Hedged", SHARES, "NIFTY 50"];
      at("real-markets").replaceChildren(table(["Average quarter when the NIFTY 50 was", "Quarters", ...titles], Object.entries(x.quarters).map(([kind, f]) => ({ label: kind, cells: [String(f.count), ...sides.map(s => signed(f[s]))] }))));
      at("real-falls").replaceChildren(table(["Falls of the NIFTY 50 over 15%", ...titles], x.falls.map(f => ({ label: `${day(f.from)} to ${day(f.to)}`, cells: sides.map(s => signed(f[s])) }))));
    });
    const rows = Object.entries(data.parts).flatMap(([name, parts]) => [{ group: name }, ...Object.entries(parts).map(([part, f]) => ({ label: part, cells: ["design", "check", "accounts", "sealed"].filter(has).flatMap(p => f[p] ? [pc(f[p].spread), num(f[p].spread_t, 1)] : ["", ""]) }))]);
    if (rows.length) at("real-parts").replaceChildren(table(["Best less worst fifth among", ...["design", "check", "accounts", "sealed"].filter(has).flatMap(p => [PERIODS[p], "t"])], rows));
  }

  function indices() {
    const { indices: pairs, steps, to } = data.after;
    if (!pairs) return;
    at("nse-indices").replaceChildren(table([`1 Jan 2021 to ${day(to)}`, "Mine, net", "NSE's index", "Sharpe, mine", "NSE's", "Worst fall, mine", "NSE's"],
      Object.entries(pairs).map(([name, { mine, index }]) => ({ label: name, cells: [pc(mine.cagr), pc(index.cagr), num(mine.sharpe), num(index.sharpe), pc(mine.drawdown, 0), pc(index.drawdown, 0)] }))));
    const rows = Object.entries(steps);
    at("nse-steps").replaceChildren(table(["From NSE's momentum index to my portfolio, one change at a time", "Return a year", "Change", "Sharpe", "Worst fall"],
      rows.map(([label, x], i) => ({ label, cells: [pc(x.cagr), i ? signed(x.cagr - rows[i - 1][1].cagr) : "", num(x.sharpe), pc(x.drawdown, 0)] }))));
  }

  function sources() {
    const { agreement, ...sources } = data.after["second source"] ?? {};
    if (!agreement) return;
    at("second-source").replaceChildren(table(["2021 to 2026, with", "Momentum, net", "Sharpe", "Worst fall", "All shares, net", "Ahead"],
      Object.entries(sources).map(([label, { momentum, "all shares": shares }]) => ({ label, cells: [pc(momentum.cagr), num(momentum.sharpe), pc(momentum.drawdown, 0), pc(shares.cagr), signed(momentum.cagr - shares.cagr)] }))),
      el("p", "figure-note", `${pc(agreement["within 0.1 point"])} of ${agreement.returns.toLocaleString("en-IN")} daily returns agree within 0.1 point. The ${agreement["further apart than 5 points"]} that are over 5 points apart are demergers, splits and rights issues; there the study's return is kept.`));
  }

  // ---- beside chandelier

  function mix() {
    const cases = Object.keys(data.mix);
    if (!cases.length) return;
    select(at("mix-controls"), "Pair", [["", cases]], cases[0], name => {
      const x = data.mix[name], shares = Object.keys(x.mixes);
      at("mix-chart").replaceChildren(titled("Sharpe by how much of the risk money is in shares", curves([{ name: "Sharpe", color: "series-2", values: shares.map(s => x.mixes[s].sharpe) }], { label: `${name}: Sharpe of mixes`, x: shares, xName: "in shares", format: v => num(v) })));
      at("mix-table").replaceChildren(table(["In shares", "Return", "Volatility", "Sharpe", "Worst fall"], shares.map(s => ({ label: s, base: s === "0%" || s === "100%", cells: [pc(x.mixes[s].cagr), pc(x.mixes[s].volatility), num(x.mixes[s].sharpe), pc(x.mixes[s].drawdown)] }))),
        el("p", "figure-note", `From ${day(x.from)}. The two returns have a monthly correlation of ${num(x.correlation)}.`));
    });
  }

  function checks() {
    if (!Object.keys(data.checks).length) return;
    const c = data.checks, random = Object.entries(c).filter(([k]) => k.startsWith("random")).map(([, v]) => v);
    const range = f => `${pc(Math.min(...random.map(f)))} to ${pc(Math.max(...random.map(f)))}`;
    at("checks-table").replaceChildren(table(["Check of the engine", "Result", "Expected"], [
      { label: "My momentum factor against IIM Ahmedabad's, monthly correlation", cells: [num(c["published factor"].correlation), "at least 0.80"] },
      { label: "Its average month, mine and theirs", cells: [`${pc(c["published factor"].mine, 2)} and ${pc(c["published factor"].theirs, 2)}`, "close"] },
      { label: "A score that peeks a month ahead, a year", cells: [pc(c["peeking a month ahead"].net, 0), "absurdly high"] },
      { label: "Random shares each month, before costs", cells: [range(r => r.gross), `near all shares, ${pc(c["whole universe"].gross)}`] },
      { label: "The same after costs", cells: [range(r => r.net), "lower by the costs"] },
      { group: "What the usual shortcuts would have shown, before costs" },
      ...Object.entries(c.survivors).map(([label, value]) => ({ label, cells: [pc(value), ""] }))]));
  }

  const parts = { targets, compare, single, overview, factor, matrix, settings, costs, robustness, indices, sources, mix, checks };
  for (const build of Object.values(parts)) build();
  themeSwitch(at("theme-toggle"), () => redraws.forEach(draw => draw()));
})();
