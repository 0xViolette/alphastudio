// The report on the two dual momentum videos. Styling and components come from ui/design/, inlined ahead of this
// script: el, percent, tone, scrollable, svg, token, chartOptions, themeSwitch.
(() => {
  const data = JSON.parse(document.getElementById("data").textContent);
  const at = id => document.getElementById(id);
  const pc = (x, digits = 1) => (x === null || x === undefined ? "–" : percent(x, digits).replace("-", "−"));
  const signed = (x, digits = 1) => {
    const shown = Number((100 * x).toFixed(digits)) / 100; // so that −0.3% is not "−0%" in red
    return { text: `${shown > 0 ? "+" : ""}${pc(shown, digits)}`, tone: tone(shown) };
  };
  const num = (x, digits = 2) => (x === null || x === undefined ? "–" : (Number(x.toFixed(digits)) + 0).toFixed(digits).replace("-", "−")); // + 0 makes a zero of -0
  const day = iso => new Date(iso).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });
  const redraws = [];

  /** One name and one colour for each way to invest, everywhere on the page. */
  const WAYS = {
    wrong: ["As in the video", "series-5"], right: ["Corrected", "series-1"], rule: ["The free rule", "series-1"], half: ["Half NIFTY, half gold", "series-4"],
    stocks: ["NIFTY 50", "series-2"], gold: ["Gold", "series-3"], paid: ["The paid strategy, my version", "series-6"],
  };
  const WIDE = 1072; // a drawing as wide as the page's text keeps its letters the same size
  const RETURNS = ["Return a year", "Sharpe", "Worst fall"];
  const measures = x => [pc(x.cagr), num(x.sharpe), pc(x.drawdown, 0)];
  const middle = values => [...values].sort((a, b) => a - b)[Math.floor(values.length / 2)];

  /** About six round values between low and high. */
  function ticks(low, high) {
    const size = 10 ** Math.floor(Math.log10((high - low) / 6)), step = [1, 2, 5, 10].find(k => k * size * 6 >= high - low) * size;
    return Array.from({ length: Math.floor(high / step) - Math.ceil(low / step) + 1 }, (_, i) => (Math.ceil(low / step) + i) * step);
  }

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

  /** Rows of { label, cells, group, base }; a cell is its text, or { text, tone }. */
  function table(headers, rows, kind = "") {
    const wrap = scrollable(el("div", "table-scroll"));
    const node = el("table", kind);
    const head = el("tr");
    headers.forEach((header, i) => head.append(el("th", i ? "num" : "", header)));
    const thead = el("thead"), body = el("tbody");
    thead.append(head);
    for (const row of rows) {
      const tr = el("tr", row.group ? "group" : row.base ? "base" : "");
      const name = el("th", "", row.label ?? row.group);
      if (row.group) name.colSpan = headers.length;
      tr.append(name, ...(row.cells ?? []).map(cell => el("td", `num ${cell.tone ?? ""}`, cell.text ?? cell)));
      body.append(tr);
    }
    node.append(thead, body);
    wrap.append(node);
    return wrap;
  }

  function fallen(values) {
    let peak = 0;
    return values.map(value => value / (peak = Math.max(peak, value)) - 1);
  }

  function timeChart(host, label, { days, series }, names, { falls = false, times = 1, sign = "₹", rename = {} } = {}) {
    const lines = names.map(name => ({ name: rename[name] ?? WAYS[name][0], color: WAYS[name][1], values: series[name].map(v => v * times) }));
    const format = v => `${sign}${v >= 100 ? Math.round(v).toLocaleString("en-IN") : v.toFixed(times > 1 ? 0 : 2)}`;
    const legend = el("div", "legend");
    const items = lines.map(line => {
      const item = el("span", "legend-item", line.name), swatch = el("i"), value = el("span", "legend-value");
      item.prepend(swatch);
      item.append(value);
      legend.append(item);
      return { swatch, value };
    });
    const box = el("div", `chart ${falls ? "large" : ""}`);
    box.setAttribute("role", "img");
    box.setAttribute("aria-label", label);
    host.replaceChildren(legend, box);
    let chart;
    const draw = () => {
      chart?.remove();
      chart = LightweightCharts.createChart(box, chartOptions({
        handleScroll: { mouseWheel: false, vertTouchDrag: false }, handleScale: { mouseWheel: false }, timeScale: { timeVisible: false },
      }));
      const add = (values, color, pane, own) => chart.addSeries(LightweightCharts.LineSeries, {
        color, lineWidth: 2, priceLineVisible: false, lastValueVisible: false, priceFormat: { type: "custom", minMove: 0.0001, formatter: own },
      }, pane).setData(days.map((time, i) => ({ time, value: values[i] })));
      lines.forEach((line, i) => {
        const color = token(line.color);
        items[i].swatch.style.background = color;
        add(line.values, color, 0, format);
        if (falls) add(fallen(line.values), color, 1, v => pc(v, 0));
      });
      chart.priceScale("right", 0).applyOptions({ mode: LightweightCharts.PriceScaleMode.Logarithmic });
      if (falls) chart.panes()[1].setStretchFactor(0.45);
      const say = index => lines.forEach((line, i) => (items[i].value.textContent = format(line.values[index])));
      say(days.length - 1);
      chart.subscribeCrosshairMove(({ time }) => say(time ? days.indexOf(time) : days.length - 1));
      chart.timeScale().fitContent();
    };
    draw();
    redraws.push(draw);
  }

  const plot = (width, height, label) => svg("svg", { class: "plot", viewBox: `0 0 ${width} ${height}`, role: "img", "aria-label": label });

  /** How often each value came up, with [marks] of { value, text, color } standing over it. */
  function histogram(values, marks, { label, axis, unit, bins = 30 }) {
    const [width, height, bottom, line] = [WIDE, 260, 38, 17], top = marks.length * line + 10;
    const node = plot(width, height, label);
    const low = Math.min(...values, ...marks.map(m => m.value)) - 0.005, high = Math.max(...values, ...marks.map(m => m.value)) + 0.005;
    const px = v => 20 + ((v - low) / (high - low)) * (width - 40);
    const count = Array(bins).fill(0);
    for (const v of values) count[Math.min(bins - 1, Math.floor(((v - low) / (high - low)) * bins))] += 1;
    const most = Math.max(...count), step = (high - low) / bins;
    count.forEach((n, i) => {
      const tall = (n / most) * (height - top - bottom);
      const bar = svg("rect", { x: px(low + i * step) + 1, width: (width - 40) / bins - 2, y: height - bottom - tall, height: tall, rx: 2, fill: "currentColor", opacity: 0.45 });
      bar.append(svg("title", {}, `${n} ${unit} between ${pc(low + i * step)} and ${pc(low + (i + 1) * step)}`));
      node.append(bar);
    });
    node.append(svg("line", { x1: 20, x2: width - 20, y1: height - bottom, y2: height - bottom, stroke: "currentColor", opacity: 0.4 }));
    marks.forEach(({ value, text, color }, i) => {
      const x = px(value), y = line * (i + 1) - 2, left = x > width - 220;
      node.append(svg("line", { x1: x, x2: x, y1: y - 9, y2: height - bottom, stroke: `var(--${color})`, "stroke-width": 2 }),
        svg("text", { class: "value", x: x + (left ? -7 : 7), y, "text-anchor": left ? "end" : "start" }, `${text} ${pc(value)}`));
    });
    for (const v of ticks(low, high)) node.append(svg("text", { x: px(v), y: height - 21, "text-anchor": "middle" }, pc(v, 0)));
    node.append(svg("text", { x: width / 2, y: height - 2, "text-anchor": "middle" }, axis));
    return node;
  }

  /** One row a place, one dot for each of [ways], which maps a way to invest to its name here. */
  function dots(rows, ways, measure, format, label) {
    const names = Object.keys(ways), [width, left, right, line, top] = [WIDE, 120, 24, 23, 8], height = top + rows.length * line + 26;
    const node = plot(width, height, label);
    const all = rows.flatMap(([, x]) => names.map(name => measure(x[name])));
    const pad = (Math.max(...all) - Math.min(...all)) * 0.05, low = Math.min(...all) - pad, high = Math.max(...all) + pad;
    const px = v => left + ((v - low) / (high - low)) * (width - left - right);
    for (const v of ticks(low, high)) {
      node.append(svg("line", { x1: px(v), x2: px(v), y1: top, y2: height - 24, stroke: "var(--grid)" }), svg("text", { x: px(v), y: height - 8, "text-anchor": "middle" }, format(v)));
    }
    rows.forEach(([place, x], i) => {
      const y = top + (i + 0.5) * line, own = names.map(name => measure(x[name]));
      node.append(svg("text", { class: "value", x: left - 12, y: y + 4, "text-anchor": "end" }, place), svg("line", { x1: px(Math.min(...own)), x2: px(Math.max(...own)), y1: y, y2: y, stroke: "currentColor", opacity: 0.35 }));
      names.forEach((name, k) => {
        const dot = svg("circle", { cx: px(own[k]), cy: y, r: 5.5, fill: `var(--${WAYS[name][1]})` });
        dot.append(svg("title", {}, `${place}. ${ways[name]}: ${format(own[k])}`));
        node.append(dot);
      });
    });
    return node;
  }

  function legend(entries) {
    const row = el("div", "legend");
    for (const [name, color] of entries) {
      const item = el("span", "legend-item", name), swatch = el("i");
      swatch.style.background = `var(--${color})`;
      item.prepend(swatch);
      row.append(item);
    }
    return row;
  }

  const note = text => el("p", "figure-note", text);

  /** One row a period: what each way made, then the Sharpe and worst fall of those that matter. */
  const periods = (spans, titles, names) => table(["Return a year", ...names, "Sharpe: rule", "half and half", "Worst fall: rule", "half and half", "stocks"],
    Object.entries(titles).map(([span, label]) => ({ label, base: span === "all", cells: [...["rule", "half", "stocks", "gold"].map(way => pc(spans[span][way].cagr)),
      ...["rule", "half"].map(way => num(spans[span][way].sharpe)), ...["rule", "half", "stocks"].map(way => pc(spans[span][way].drawdown, 0))] })));

  // ---- the answer

  function answer() {
    const all = data.india.spans.all, paid = data.paid.spans.all;
    at("answer-table").replaceChildren(table(["After costs, before tax", ...RETURNS], [
      { group: "The free rule, March 2001 to December 2026" },
      ...["rule", "half", "stocks", "gold"].map(name => ({ label: WAYS[name][0], base: name === "rule", cells: measures(all[name]) })),
      { group: "The paid strategy, March 2007 to December 2026" },
      ...["paid", "half", "stocks"].map(name => ({ label: WAYS[name][0], base: name === "paid", cells: measures(paid[name]) }))]));
  }

  // ---- the mistake

  function video() {
    const { wrong, right, examples, lines } = data.video, held = ["the deposit", "NIFTY", "gold"];
    timeChart(at("video-chart"), "What 100 rupees became, as in the video and corrected", lines, ["wrong", "right", "stocks", "gold"], { times: 100, rename: { stocks: "NIFTY fund", gold: "Gold fund" } });
    at("video-weeks").replaceChildren(table(["Week ending", "Held that week", "Chosen at its close", "NIFTY that week", "Gold that week", "The video books", "You would have had"],
      examples.map(x => ({ label: day(x.day), cells: [held[x.from], held[x.to], signed(x.stocks), signed(x.gold), signed(x.credited), signed(x.earned)] }))));
    const s = x => x.Strategy, rows = [["₹100 became", x => `₹${Math.round(100 * (1 + x.total))}`], ["Return a year", x => pc(x.cagr)], ["Worst fall, weekly closes", x => pc(x.drawdown)],
      ["Average 1-year return", x => pc(x["rolling 1"])], ["Average 3-year return, a year", x => pc(x["rolling 3"])], ["Average 5-year return, a year", x => pc(x["rolling 5"])]];
    const video = ["₹482", "18.8%", "−11.4%", "20.0%", "21.8%", "22.3%"], now = ["₹294", "12.5%", "−18.0%", "14.0%", "14.8%", "15.3%"];
    at("video-claims").replaceChildren(table(["April 2015 to May 2024", "Video and blog", "Rebuilt with the mistake", "Description now", "Rebuilt without it", "NIFTY fund", "Gold fund"],
      rows.map(([label, f], i) => ({ label, cells: [video[i], f(s(wrong)), now[i], f(s(right)), f(right.NIFTYBEES), f(right.GOLDBEES)] }))));
  }

  // ---- the corrected rule since 2001

  function history() {
    const { spans, lines, years } = data.india, ways = ["rule", "half", "stocks", "gold"], tax = data.india["after tax"];
    timeChart(at("history-chart"), "What one rupee became since 2001, and the falls on the way", lines, ways, { falls: true });
    const titles = { "2001–2007": "2001–2007", "2007–2015": "2007–2015", "the video’s years": "2015–2024 (video)", "since then": "2024–2026 (after)", all: "2001–2026" };
    const { held, rule } = spans.all, [deposit, nifty, gold] = held.time.map(x => pc(x, 0));
    at("history-table").replaceChildren(periods(spans, titles, ways.map(name => WAYS[name][0])),
      note(`The rule switched ${num(held.switches / rule.years, 1)} times a year. It held NIFTY ${nifty} of the time, gold ${gold} and the deposit ${deposit}. After May 2024 it held gold ${pc(spans["since then"].held.time[2], 0)} of the time. Half and half is evened out once a year.`));
    at("history-tax").replaceChildren(table(["All 26 years, after costs", "Before tax", "After tax", "Lost to tax"], ways.map(name => ({ label: WAYS[name][0], base: name === "rule",
      cells: [pc(spans.all[name].cagr), pc(tax[name]), pc(spans.all[name].cagr - tax[name])] }))));
    at("history-years").replaceChildren(table(["Year", ...ways.map(name => WAYS[name][0]), "Rule less half and half"], years.years.map((year, i) => ({ label: year === "2001" ? "2001, from March" : year,
      cells: [...ways.map(name => signed(years.series[name][i], 0)), signed(years.series.rule[i] - years.series.half[i], 0)] }))));
  }

  // ---- is it skill

  function skill() {
    const { luck, settings } = data;
    at("luck-chart").replaceChildren(histogram(luck.shifted, [{ value: luck.real, text: "the rule’s own dates", color: "series-1" }],
      { label: "Return a year with the same choices moved to other dates", axis: "return a year with the same choices moved to other dates", unit: "of them" }));
    const measure = { "Return a year": [x => x.cagr, v => pc(v), v => num(100 * v, 1)], Sharpe: [x => x.sharpe, v => num(v), v => num(v)] };
    segmented(at("grid-controls"), Object.keys(measure).map(k => [k, k]), "Return a year", chosen => {
      const [of, format, points] = measure[chosen], base = of(settings.compared.half);
      const gaps = settings.grid.flat().map(x => of(x) - base), most = Math.max(...gaps.map(Math.abs));
      const node = el("table", "matrix"), head = el("tr"), body = el("tbody"), thead = el("thead");
      head.append(el("th", "", "Weeks looked back"), ...settings.hurdles.map(h => el("th", "", h === null ? "T-bill" : h ? `${pc(h, 0)} hurdle` : "no hurdle")));
      thead.append(head);
      settings.weeks.forEach((weeks, i) => {
        const tr = el("tr");
        tr.append(el("th", "", String(weeks)));
        settings.grid[i].forEach((x, j) => {
          const gap = of(x) - base, td = el("td", gap > 0 ? "above" : "below", `${gap > 0 ? "+" : ""}${points(gap)}`);
          td.title = `${chosen}: ${format(of(x))}`;
          td.style.setProperty("--heat", `${Math.round(10 + (60 * Math.abs(gap)) / most)}%`);
          if (weeks === 28 && settings.hurdles[j] === 0.03) td.classList.add("own");
          tr.append(td);
        });
        body.append(tr);
      });
      node.append(thead, body);
      const wrap = scrollable(el("div", "table-scroll")), better = gaps.filter(gap => gap > 0).length;
      wrap.append(node);
      at("grid-table").replaceChildren(wrap, note(`${chosen === "Sharpe" ? "Sharpe" : "Points a year"} above or below half NIFTY and half gold, which had ${format(base)}: October 2001 to December 2026, after costs. ${better || "None"} of ${gaps.length} settings did better. The outlined cell is the video’s setting. Hurdles are for 28 weeks and grow with the look-back.`));
    });
    const { compared, others, weekdays } = settings, row = (label, x) => ({ label, base: label === "The video’s settings", cells: measures(x) });
    at("changes-table").replaceChildren(table(["October 2001 to December 2026", ...RETURNS], [...Object.entries(others).map(([label, x]) => row(label, x)),
      { group: "Deciding on another day than Friday" }, ...Object.entries(weekdays).filter(([name]) => name !== "Friday").map(([label, x]) => row(label, x)),
      { group: "To compare with" }, row("Half NIFTY 50, half gold", compared.half), row("Half Next 50, half gold", compared["half next 50"]), row("NIFTY 50", compared.stocks)]));
  }

  // ---- other markets

  function elsewhere() {
    const { US, countries } = data.elsewhere, ways = ["rule", "half", "stocks", "gold"], rename = { half: "Half stocks, half gold", stocks: "US stocks" };
    timeChart(at("us-chart"), "What one dollar became in the US since 1972", data.elsewhere["US lines"], ways, { rename, sign: "$" });
    at("us-table").replaceChildren(periods(US, Object.fromEntries(Object.keys(US).map(span => [span, span === "all" ? "1972–2026" : span])), ways.map(name => rename[name] ?? WAYS[name][0])));
    const measure = { Sharpe: [x => x.sharpe, v => num(v)], "Return a year": [x => x.cagr, v => pc(v)], "Worst fall": [x => x.drawdown, v => pc(v, 0)] }, shown = { rule: "The free rule", half: "Half stocks, half gold", stocks: "Stocks alone" };
    segmented(at("country-controls"), Object.keys(measure).map(k => [k, k]), "Sharpe", chosen => {
      const [of, format] = measure[chosen], rows = Object.entries(countries).sort(([, a], [, b]) => of(b.rule) - of(a.rule));
      const wins = other => rows.filter(([, x]) => of(x.rule) > of(x[other])).length;
      at("country-chart").replaceChildren(legend(Object.entries(shown).map(([way, name]) => [name, WAYS[way][1]])), dots(rows, shown, of, format, `${chosen} in ${rows.length} countries`),
        note(`${chosen}, October 2001 to October 2026. The rule did better than half and half in ${wins("half")} of ${rows.length} countries and better than stocks alone in ${wins("stocks")}.`));
    });
  }

  // ---- the paid strategy

  function paid() {
    const { spans, lines, readings, live, starts, closed, parts } = data.paid, claims = data.claims, own = data.paid.readings.flatMap(x => x.live);
    const ways = ["paid", "half", "stocks", "rule"], phases = claims.phases, taxed = data.paid["taxed each year"], range = [Math.min(...own), Math.max(...own)];
    const base = readings.find(x => x.reading.classes.join() === "12" && x.reading.shares.join() === "12" && !x.reading.skip && x.reading.keep === 15);
    at("paid-claims").replaceChildren(table(["The claim", "What I found", "Verdict"], [
      ["NIFTY 50 from 7 Dec 2025 to 23 Nov 2026: −3.2%", `${pc(claims.year)}, or ${pc(live.stocks)} with dividends`, "Right"],
      ["NIFTY 50 in the three phases: −11.6%, +3.9%, +5.4%", phases["Nifty 50"].map(x => signed(x).text).join(", "), "Right"],
      ["Small and micro caps rebounded about 19% and 27%", `${signed(phases["Nifty Smallcap 250"][1]).text} and ${signed(phases["Nifty Microcap 250"][1]).text}`, "Right"],
      ["Gold jumped about 18% in one January week and gave back about 15% in the next", claims["gold weeks"].map(x => signed(x).text).join(", then "), "Right"],
      ["22% in a year, over 15 points ahead of mid, small and micro caps", `${num((0.22 - claims.filmed["Mid caps"]) * 100, 0)} points ahead of mid caps, ${num((0.22 - claims.filmed["Small caps"]) * 100, 0)} ahead of small caps; I had no December prices for micro caps`, "Not for small caps"],
      ["The strategy made 18.7%, before costs and tax", `The full holdings are not public. The same rules made ${pc(Math.min(...base.live), 0)} to ${pc(Math.max(...base.live), 0)} in my test, depending on the day of the month they trade`, "Believable"],
      ["44% winners, and an average win 2.8 times the average loss", `${pc(closed.won, 0)} and ${num(closed.gain / -closed.loss, 1)} times, over 20 years of the same rules`, "Usual for this method"],
      ["Money goes only to the best two of four classes", "The review’s own list for 23 Nov 2026: 40% micro caps, 40% large caps, 20% REITs and InvITs", "Three classes, not two"],
      ["Tested over 20 years", "No results are published; mine are below", "Cannot be checked"],
    ].map(([label, ...cells]) => ({ label, cells })), "words"));
    timeChart(at("paid-chart"), "What one rupee became since March 2007, and the falls on the way", lines, ways, { falls: true });
    const titles = { "2007–2015": "Mar 2007 – 2015", "2016–2020": "2016–2020", "2021–2026": "2021–2026", all: "All 20 years" };
    at("paid-table").replaceChildren(table(["After costs", ...Object.values(titles).flatMap(title => [title, "worst fall"]), "Sharpe, all"], ways.map(name => ({ label: WAYS[name][0], base: name === "paid",
      cells: [...Object.keys(titles).flatMap(span => [pc(spans[span][name].cagr), pc(spans[span][name].drawdown, 0)]), num(spans.all[name].sharpe)] }))),
      note(`Shares are bought at the next day’s average price, with fees, taxes on the trade and the bid–ask spread on ₹25 lakh: ${pc(data.paid.cost)} a year in all. With 20% tax on each year’s gain as well, the paid strategy makes ${pc(taxed.paid)} a year, half and half ${pc(taxed.half)} and the NIFTY 50 ${pc(taxed.stocks)}.`));
    at("live-chart").replaceChildren(histogram(own, [{ value: 0.187, text: "their result", color: "series-5" }, { value: claims.year, text: "NIFTY 50", color: "series-2" }],
      { label: "Return over the reviewed year for each way to fill the gaps", axis: "return from 5 December 2025 to 23 November 2026, before costs", unit: "versions", bins: 26 }),
      note(`${readings.length} ways to fill the gaps, each on 4 different days of the month. They made ${pc(range[0])} to ${pc(range[1])}. ${pc(own.filter(x => x >= 0.187).length / own.length, 0)} of them made 18.7% or more, and all beat the NIFTY 50. With shares drawn at random from the same groups the middle result was ${pc(middle(data.paid.random.flatMap(x => x.live)))}.`));
    at("readings-chart").replaceChildren(histogram(readings.map(x => x.spans.all.cagr), [{ value: spans.all.stocks.cagr, text: "NIFTY 50", color: "series-2" }, { value: spans.all.half.cagr, text: "half NIFTY, half gold", color: "series-4" }, { value: base.spans.all.cagr, text: "my version", color: "series-6" }],
      { label: "Return a year since 2007 for each way to fill the gaps", axis: "return a year, March 2007 to December 2026, after costs", unit: "versions", bins: 24 }),
      note(`Their worst falls were ${pc(Math.max(...readings.map(x => x.spans.all.drawdown)), 0)} to ${pc(Math.min(...readings.map(x => x.spans.all.drawdown)), 0)}. My version ranks by 12-month return, as the author’s own rotation sheet does. It is not the best of the ${readings.length}.`));
    at("parts-table").replaceChildren(table(["March 2007 to December 2026, after costs", ...RETURNS], [...Object.entries(parts).map(([label, x], i) => ({ label, base: !i, cells: measures(x.spans.all) })),
      { label: "As published, but with shares drawn at random (middle of 60)", cells: [pc(middle(data.paid.random.map(x => x.cagr))), num(middle(data.paid.random.map(x => x.sharpe))), pc(middle(data.paid.random.map(x => x.drawdown)), 0)] }]));
  }

  for (const build of [answer, video, history, skill, elsewhere, paid]) build();
  themeSwitch(at("theme-toggle"), () => redraws.forEach(draw => draw()));
})();
