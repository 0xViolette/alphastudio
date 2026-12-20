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

/** A panel: a titled head with an optional hint, semantic heading level, and a body for content. */
export function panel(title, { hint, id, level = 2 } = {}) {
  const section = el("section", "panel");
  if (id) section.id = id;
  const head = el("div", "panel-head");
  head.append(el(`h${level}`, "", title));
  if (hint) head.append(el("span", "hint", hint));
  const body = el("div", "panel-body");
  section.append(head, body);
  return { section, body };
}

/** Summary figures from rows of {label, value, note, sign}; `lead` sets the first four large. */
export function cards(rows, { lead = false } = {}) {
  const grid = el("div", lead ? "cards lead" : "cards");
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

/** Lets the keyboard scroll [element] sideways: a tab stop, but only while its content is wider than it. */
export function scrollable(element) {
  new ResizeObserver(() => (element.tabIndex = element.scrollWidth > element.clientWidth ? 0 : -1)).observe(element);
  return element;
}

/** A table of preformatted cells; `align` marks right-aligned (numeric) columns. */
export function dataTable(headers, rows, align = []) {
  const wrap = scrollable(el("div", "table-scroll"));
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
  const wrap = scrollable(el("div", "table-scroll"));
  const table = el("table", "monthly");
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

// Icons from Lucide (lucide-static 1.91.0, ISC licence in LICENSE-Lucide.txt), each its shapes on a
// 24 × 24 grid, stroked in the text colour (svg.icon in controls.css).
const ICONS = {
  sun: [
    ["circle", { cx: 12, cy: 12, r: 4 }],
    ...["M12 2v2", "M12 20v2", "m4.93 4.93 1.41 1.41", "m17.66 17.66 1.41 1.41", "M2 12h2", "M20 12h2", "m6.34 17.66-1.41 1.41", "m19.07 4.93-1.41 1.41"].map(d => ["path", { d }]),
  ],
  moon: [["path", { d: "M20.985 12.486a9 9 0 1 1-9.473-9.472c.405-.022.617.46.402.803a6 6 0 0 0 8.268 8.268c.344-.215.825-.004.803.401" }]],
  plus: [["path", { d: "M5 12h14" }], ["path", { d: "M12 5v14" }]],
  search: [["circle", { cx: 11, cy: 11, r: 8 }], ["path", { d: "m21 21-4.34-4.34" }]],
  palette: [
    ["path", { d: "M12 22a1 1 0 0 1 0-20 10 9 0 0 1 10 9 5 5 0 0 1-5 5h-2.25a1.75 1.75 0 0 0-1.4 2.8l.3.4a1.75 1.75 0 0 1-1.4 2.8z" }],
    ...[[13.5, 6.5], [17.5, 10.5], [6.5, 12.5], [8.5, 7.5]].map(([cx, cy]) => ["circle", { cx, cy, r: 0.5, fill: "currentColor" }]),
  ],
  "chevron-down": [["path", { d: "m6 9 6 6 6-6" }]],
};
const shapes = name => ICONS[name].map(([tag, attributes]) => svg(tag, attributes));

/** One of the ICONS, hidden from screen readers: the button holding it carries the words. */
export function icon(name) {
  const node = svg("svg", { class: "icon", viewBox: "0 0 24 24", "aria-hidden": "true" });
  node.append(...shapes(name));
  return node;
}

/**
 * The theme switch's icon: a moon in the dark theme, a sun in the light one. It holds both, and CSS shows
 * the one for the page's data-theme (.theme-icon in controls.css), so it never needs redrawing.
 */
export function themeIcon() {
  const node = svg("svg", { class: "icon theme-icon", viewBox: "0 0 24 24", "aria-hidden": "true" });
  for (const name of ["sun", "moon"]) {
    const group = svg("g", { class: name });
    group.append(...shapes(name));
    node.append(group);
  }
  return node;
}

/**
 * The page's theme, dark or light: the computer's appearance setting until [button] picks the other,
 * remembered per browser (the analytics app keeps the same "theme" key). [redraw] runs after every
 * change, for charts that read the tokens when drawn.
 */
export function themeSwitch(button, redraw) {
  const root = document.documentElement;
  const system = matchMedia("(prefers-color-scheme: light)");
  const chosen = () => ["dark", "light"].find(theme => theme === localStorage.getItem("theme"));
  const current = () => chosen() ?? (system.matches ? "light" : "dark");
  const show = () => {
    root.dataset.theme = current();
    button.title = `Switch to ${current() === "dark" ? "light" : "dark"} theme`;
    button.setAttribute("aria-label", button.title);
    redraw();
  };
  button.replaceChildren(themeIcon());
  button.addEventListener("click", () => {
    localStorage.setItem("theme", current() === "dark" ? "light" : "dark");
    show();
  });
  system.addEventListener("change", () => chosen() || show());
  show();
}
