// The report on partners for chandelier. Styling and components come from ui/design/, inlined ahead of this script:
// el, percent, tone, scrollable, svg, token, chartOptions, themeSwitch.
(() => {
  const data = JSON.parse(document.getElementById("data").textContent);
  const at = id => document.getElementById(id);
  const pc = (x, digits = 1) => (x === null || x === undefined ? "–" : percent(x, digits).replace("-", "−"));
  const signed = (x, digits = 1) => {
    const shown = Number((100 * x).toFixed(digits)) / 100; // so that −0.3% is not "−0%" in red
    return { text: `${shown > 0 ? "+" : ""}${pc(shown, digits)}`, tone: tone(shown) };
  };
  const num = (x, digits = 2) => (x === null || x === undefined ? "–" : (Number(x.toFixed(digits)) + 0).toFixed(digits).replace("-", "−")); // + 0 makes a zero of -0
  const redraws = [];

  /** One name and one colour for each account, everywhere on the page. */
  const WAYS = { alone: ["Chandelier alone", "series-2"], short: ["With the opening short", "series-3"], gold: ["With momentum and gold", "series-4"], both: ["With both", "series-1"] };
  const WIDE = 1072; // a drawing as wide as the page's text keeps its letters the same size

  /** About six round values between low and high. */
  function ticks(low, high) {
    const size = 10 ** Math.floor(Math.log10((high - low) / 6)), step = [1, 2, 5, 10].find(k => k * size * 6 >= high - low) * size;
    return Array.from({ length: Math.floor(high / step) - Math.ceil(low / step) + 1 }, (_, i) => (Math.ceil(low / step) + i) * step);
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

  const note = text => el("p", "figure-note", text);

  /** One bar a month, its value written over it. */
  function bars(values, label) {
    const [height, base, room] = [230, 24, 20], names = Object.keys(values), all = Object.values(values), node = plot(WIDE, height, label);
    const high = Math.max(...all, 0), low = Math.min(...all, 0), py = v => room + ((high - v) / (high - low)) * (height - base - 2 * room), step = WIDE / names.length;
    names.forEach((name, i) => {
      const v = values[name], x = i * step + step * 0.2, y = Math.min(py(v), py(0));
      const bar = svg("rect", { x, y, width: step * 0.6, height: Math.max(Math.abs(py(v) - py(0)), 1), rx: 4, fill: `var(--${v < 0 ? "negative" : "positive"})` });
      const month = new Date(`${name}-01`).toLocaleDateString("en-IN", { month: "short" }), shown = signed(v / 100).text;
      bar.append(svg("title", {}, `${month} 2026: ${shown}`));
      node.append(bar, svg("text", { class: "value", x: x + step * 0.3, y: v < 0 ? y + Math.abs(py(v) - py(0)) + 14 : y - 6, "text-anchor": "middle" }, shown),
        svg("text", { x: x + step * 0.3, y: height - 4, "text-anchor": "middle" }, month));
    });
    node.append(svg("line", { x1: 0, x2: WIDE, y1: py(0), y2: py(0), stroke: "currentColor", opacity: 0.4 }));
    return node;
  }

  const [OPEN, GOLD] = ["2 Rs 100 crore a day", "7 as found"], picks = data.combine.picks;
  const range = ([a, b]) => `${num(a)} to ${num(b)}`;

  function answer() {
    const { accounts, partners } = data, row = name => ({ label: WAYS[name][0], base: name === "both", cells: [pc(accounts[name][0]), num(accounts[name][1]), pc(accounts[name][2])] });
    at("answer-table").replaceChildren(table(["25 October 2021 to 23 December 2026, after costs", "Average return a year", "Sharpe", "Worst fall"], [...Object.keys(WAYS).map(row),
      { group: "The partners on their own" }, { label: "Opening short", cells: [pc(partners.short[0]), num(partners.short[1]), pc(partners.short[2])] },
      { label: "Momentum and gold", cells: [pc(partners.gold[0]), num(partners.gold[1]), pc(partners.gold[2])] }]),
      note("Chandelier and each partner work on the same ₹1 crore. Returns are yearly averages, not compounded."));
    timeChart(at("answer-chart"), "What 100 rupees became, and the falls on the way", data.lines, Object.keys(WAYS), { falls: true, times: 100 });
    const o = picks[OPEN], g = picks[GOLD], y = data["2026"];
    at("short-words").textContent = `Sharpe ${num(o.alone)} alone from October 2021 to 2025, and ${num(y["as it is"])} in 2026. With chandelier the Sharpe rises by ${num(o.gain)} and the worst fall shrinks from ${pc(o["solo fall %"] / 100)} to ${pc(o["pair fall %"] / 100)}. It was better in all five years.`;
    at("gold-words").textContent = `Sharpe ${num(g.alone)} alone. With chandelier the Sharpe rises by ${num(g.gain)}, but at the size the pass mark uses the worst fall is ${pc(g["pair fall %"] / 100)}, one point deeper. At an equal ₹1 crore it is shallower: ${pc(data.accounts.gold[2])}.`;
  }

  function short() {
    at("month-chart").replaceChildren(bars(data.months, "Return of the opening short in each month of 2026"), note("Of the capital, after costs. January to 23 December 2026, 292 trades."));
    const a = data.opening, b = data["2026"], s = x => num(x?.sharpe ?? x), later = n => `filled at the open ${n} min after`, name = `${OPEN}, by account`;
    const rows = [["As it is", "as it is"], ["Filled 1 minute after the break", later(1)], ["Filled 2 minutes after", later(2)], ["Filled 5 minutes after", later(5)], ["Without its five best shares", "without the best 5 shares"]];
    at("doubts-table").replaceChildren(table(["Sharpe after costs", "Oct 2021 – 2025", "2026"], [
      ...rows.map(([label, key], i) => ({ label, base: !i, cells: [s(a[key]), s(b[key])] })),
      { label: "Without its five best days", cells: [num(picks[OPEN]["alone without best 5 days"]), num(b["without the best 5 days"])] },
      { group: "By size of the account" }, ...["100", "30", "10", "5"].map(k => ({ label: `₹${k === "100" ? "1 crore" : `${k} lakh`}`, cells: [num(a[name][`Rs ${k} lakh`]), num(b["by account"][`Rs ${k} lakh`])] })),
      { group: "Other F&O shares that fell that morning on at least their usual volume, drawn at random" }, { label: "Average of 2,000 draws", cells: [num(a["random shares"].random), num(b["random shares"].random)] },
      { label: "Draws that did as well", cells: [`${a["random shares"]["luck %"]}%`, `${b["random shares"]["luck %"]}%`] }]),
      note("Until 2025, shorting any falling F&O share this way already made money; in 2026 only the ones with a volume surge did."));
  }

  function gold() {
    const g = data.gold, p = picks[GOLD], sizes = g["by account"];
    at("gold-table").replaceChildren(table(["Sharpe after costs", "2010 – 2020", "Oct 2021 – 2026"], [
      { label: "Both", base: true, cells: [num(data.tries.find(t => t.name === GOLD)["chosen on"]), num(p.alone)] },
      { label: "The shares alone", cells: [num(g["shares alone, 2010-20"]), num(g["shares alone"])] }, { label: "Gold alone", cells: [num(g["gold alone, 2010-20"]), num(g["gold alone"])] }]),
      note(`By account in the later years: ${num(sizes["Rs 100 lakh"])} with ₹1 crore, ${num(sizes["Rs 10 lakh"])} with ₹10 lakh, ${num(sizes["Rs 5 lakh"])} with ₹5 lakh. It helped chandelier in ${p["better in"]} periods since 2010, not in 2013–15 or 2026.`));
  }

  const PLAIN = {
    stocks: ["Ridge and trees averaged, 5 days ahead", "Ridge", "Trees", "No fitting, inputs averaged", "20 days ahead", "5 and 20 days ahead", "Fast inputs only", "Slow inputs only", "Traded weekly", "Long shares, short NIFTY", "Within the day, 09:20 to 15:15", "With the state of the market"],
    leads: ["Opening short, as found", "Opening short, ₹100 crore a day", "Opening short, no stop", "Opening short, after a gap down", "Opening short, 15 minutes", "Opening short, ten shares", "Momentum and gold, as found", "Momentum and gold, equal risk", "Momentum and gold, steady risk", "Momentum and gold, NIFTY hedged", "Momentum long and short, with gold", "Momentum and gold, above the 200-day average"],
    nifty: ["Ridge on prices and breadth", "Trees", "The two averaged", "Breadth only", "1 day ahead", "20 days ahead", "No fitting", "With VIX", "Options only (2024–26)", "Options and breadth (2024–26)", "Long or nothing", "Open to close"],
    neuro: ["New high or low of 72 bars", "The same, only after a losing trade", "In when markets turn loud, out when quiet", "Close beyond the trend line", "Trend-line breaks, filtered by a random forest", "Flags", "Early inverse head and shoulders", "Support and resistance", "Visibility graph", "Shapes found by grouping", "NIFTY against Bank Nifty", "One model on all his measures"],
  };
  const PICKS = { stocks: 4, leads: [2, 7], nifty: 11, neuro: 5 };

  function tries() {
    const rows = Object.entries(data.groups).flatMap(([group, title]) => [{ group: title }, ...data.tries.filter(t => t.group === group).map(t => {
      const n = parseInt(t.name, 10), good = t.later >= 0.8 && t.double > 0;
      return { label: PLAIN[group][n - 1], base: [PICKS[group]].flat().includes(n), cells: [num(t["chosen on"]), num(t["before costs"]), { text: num(t.later), tone: good ? "positive" : "" }, num(t.double)] };
    })]);
    at("tries-table").replaceChildren(table(["", "Years for choosing", "Later, before costs", "Later, after costs", "Later, double costs"], rows),
      note("Green: 0.8 or more in the later years, and a profit at double costs. Only a pick can pass, and momentum with gold then missed on its worst fall beside chandelier. The within-the-day model was chosen on 2018–2020 and ends in 2025; the opening short also ends in 2025 here. The options models have no years for choosing."));
  }

  function videos() {
    const name = t => PLAIN.neuro[parseInt(t.try, 10) - 1];
    at("shuffle-table").replaceChildren(table(["2010 to 2020, before costs", "Sharpe", "Average on shuffled prices", "Noise did as well"],
      [...data.shuffle].sort((a, b) => a["luck %"] - b["luck %"]).map(t => ({ label: name(t), cells: [num(t["gross sharpe"]), num(t.shuffled), `${t["luck %"]}%`] }))),
      note(`1,000 shuffles each, for the rules that need no fitting. Only the trend-line break passes, and it made just 0.27 after costs. He also takes trades only after a losing one. Chandelier has no such pattern: over ${data.trades.synthetic.trades} trades, wins and losses follow each other as they would by chance.`));
  }

  function mixing() {
    const names = { chandelier: "Chandelier alone", "equal risk": "Equal risk", "equal rupees": "Equal rupees", "past Sharpe": "More to what did well", "least variance": "Least variance", ridge: "Learnt by a model", "equal risk, steady volatility": "Equal risk, steady volatility" };
    const rows = Object.entries(data.combine["all three to 2026"]).map(([key, x]) => ({ label: names[key], base: key === "equal rupees", cells: [num(x.sharpe), pc(x["fall %"] / 100), x.range ? range(x.range) : "–"] }));
    at("ways-table").replaceChildren(table(["October 2021 to December 2026", "Sharpe", "Worst fall", "Gain in Sharpe, 95% range"], rows),
      note("The model that learns the weights does no better than equal risk. The five ways that share out risk need the partners at about twice their tested size, so equal rupees is the figure to trust."));
    const size = Object.entries(data.mix["all three"]).map(([key, [average, gain, fall, spread]]) => ({ label: key === "chandelier alone" ? "Chandelier alone" : `Partners at ₹${{ 0.5: "50 lakh", 1: "1 crore", 1.5: "1.5 crore", 2: "2 crore" }[parseFloat(key.split(" ").pop())]} each`,
      base: key.endsWith("1.0"), cells: [pc(gain / 100), num(average), pc(fall / 100), spread ? range(spread) : "–"] }));
    at("sizes-table").replaceChildren(table(["Beside chandelier on ₹1 crore", "Average return a year", "Sharpe", "Worst fall", "Gain in Sharpe, 95% range"], size), note("Costs are worked out again at each size."));
  }

  for (const build of [answer, short, gold, tries, videos, mixing]) build();
  themeSwitch(at("theme-toggle"), () => redraws.forEach(draw => draw()));
})();
