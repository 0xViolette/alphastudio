// Component builders for pages that have no framework: each returns a DOM node
// carrying the classes defined in components/*.css, so a static page and the
// Solid app render the same markup.
//
// Plain ES, like charts.js: static pages inline it with `export` removed, so
// keep it to top-level declarations.

export const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

export const percent = (value, digits = 2) => `${(value * 100).toFixed(digits)}%`;

export const money = value => `${value >= 0 ? "+" : ""}${value.toLocaleString(undefined, { maximumFractionDigits: 0 })}`;

/** "positive" or "negative" by sign, or "" for none or zero. */
export const tone = sign => (sign > 0 ? "positive" : sign < 0 ? "negative" : "");

/** The tone of a preformatted value by its leading sign: "+1.2%" is positive. */
export const textTone = text =>
  typeof text !== "string" ? "" : /^\+\d/.test(text) ? "positive" : /^[-−]\d/.test(text) ? "negative" : "";

/** An element with classes (space-separated, empty ones ignored) and text. */
export function el(tag, className = "", text) {
  const node = document.createElement(tag);
  const classes = className.split(" ").filter(Boolean);
  if (classes.length) node.classList.add(...classes);
  if (text !== undefined) node.textContent = text;
  return node;
}

/** A glass panel: a titled head with an optional hint, and a body for content. */
export function panel(title, { hint, id } = {}) {
  const section = el("section", "panel");
  if (id) section.id = id;
  const head = el("div", "panel-head");
  head.append(el("h2", "", title));
  if (hint) head.append(el("span", "hint", hint));
  const body = el("div", "panel-body");
  section.append(head, body);
  return { section, body };
}

/** Summary cards from rows of {label, value, note, sign}. */
export function cards(rows) {
  const grid = el("div", "cards");
  for (const row of rows) {
    const card = el("div", "card");
    card.append(el("span", "card-label", row.label), el("span", `card-value ${tone(row.sign)}`, row.value), el("span", "card-note", row.note));
    grid.append(card);
  }
  return grid;
}

/** A label / value / note table from rows of {label, value, note, sign, sub}. */
export function stats(rows) {
  const table = el("table", "stats");
  const body = el("tbody");
  for (const row of rows) {
    const tr = el("tr", row.sub ? "sub" : "");
    tr.append(el("th", "", row.label), el("td", `num ${tone(row.sign)}`, row.value), el("td", "note", row.note));
    body.append(tr);
  }
  table.append(body);
  return table;
}

/** A table of preformatted cells; `align` marks right-aligned (numeric) columns. */
export function dataTable(headers, rows, align = []) {
  const wrap = el("div", "table-scroll");
  const table = el("table");
  const head = el("tr");
  headers.forEach((header, i) => head.append(el("th", align[i] ? "num" : "", header)));
  const thead = el("thead");
  thead.append(head);
  const body = el("tbody");
  for (const row of rows) {
    const tr = el("tr");
    row.forEach((cell, i) => tr.append(el("td", `${textTone(cell)} ${align[i] ? "num" : ""}`, String(cell))));
    body.append(tr);
  }
  table.append(thead, body);
  wrap.append(table);
  return wrap;
}

/** Years by months, shaded by size. `points` shows raw values, not percentages. */
export function monthlyGrid(data, points = false) {
  const values = new Map(data.values.map(item => [`${item.year}-${item.month}`, item.value]));
  const largest = Math.max(...data.values.map(item => Math.abs(item.value)), 1e-9);
  const text = value => (points ? value.toFixed(2) : percent(value));
  const wrap = el("div", "table-scroll");
  const table = el("table");
  const head = el("tr");
  head.append(el("th", "", "Year"), ...MONTHS.map(month => el("th", "num", month)), el("th", "num", "Total"));
  const thead = el("thead");
  thead.append(head);
  const body = el("tbody");
  for (const year of data.annual) {
    const tr = el("tr");
    tr.append(el("th", "num", year.year));
    MONTHS.forEach((_, index) => {
      const value = values.get(`${year.year}-${index + 1}`);
      const cell = el("td", "num", value === undefined ? "·" : text(value));
      if (value) {
        cell.classList.add(value > 0 ? "heat-positive" : "heat-negative");
        cell.style.setProperty("--heat", `${8 + 38 * Math.min(Math.abs(value) / largest, 1)}%`);
      }
      tr.append(cell);
    });
    tr.append(el("td", `num ${tone(Math.sign(year.value))}`, text(year.value)));
    body.append(tr);
  }
  table.append(thead, body);
  wrap.append(table);
  return wrap;
}

function svg(tag, attributes, text) {
  const node = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [name, value] of Object.entries(attributes)) node.setAttribute(name, value);
  if (text !== undefined) node.textContent = text;
  return node;
}

/** Histogram bars with the fitted normal density as a line. */
export function distribution(bins, label) {
  if (!bins.length) return el("p", "muted", "No data");
  const low = bins[0].x;
  const high = bins[bins.length - 1].x;
  const top = Math.max(...bins.flatMap(bin => [bin.count, bin.density]), 1e-9);
  const x = value => 55 + ((value - low) / (high - low || 1)) * 720;
  const y = value => 225 - (value / top) * 205;
  const width = Math.max(2, (700 / bins.length) * 0.8);
  const plot = svg("svg", { class: "distribution", viewBox: "0 0 800 260", role: "img", "aria-label": label });
  for (const bin of bins) {
    plot.append(svg("rect", { x: x(bin.x) - width / 2, y: y(bin.count), width, height: 225 - y(bin.count), fill: "var(--series-1)", opacity: 0.45 }));
  }
  const density = bins.map((bin, i) => `${i ? "L" : "M"}${x(bin.x)},${y(bin.density)}`).join(" ");
  plot.append(
    svg("path", { d: density, fill: "none", stroke: "var(--negative)", "stroke-width": 2 }),
    svg("line", { x1: 45, y1: 225, x2: 785, y2: 225, stroke: "currentColor", opacity: 0.3 }),
    svg("text", { x: 45, y: 248, fill: "currentColor", "font-size": 12 }, percent(low)),
    svg("text", { x: 785, y: 248, fill: "currentColor", "font-size": 12, "text-anchor": "end" }, percent(high)),
  );
  return plot;
}
