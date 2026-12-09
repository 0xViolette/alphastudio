# Design kit

The one place AlphaStudio's look is defined. The Solid app (`ui/`), the exported
HTML reports (`analytics/templates/`) and any future UI import it; none of them
define colours, fonts or component styles of their own. It has no dependencies
and does not know about Solid, Python or this repository.

```
design/
  index.css        imports everything below, in order
  fonts.css        IBM Plex (latin) @font-face, files in fonts/
  tokens.css       the themes: colours, glass, spacing, radii, fonts
  base.css         reset, typography, tone utilities
  layout.css       .page, .page-header, .eyebrow
  surfaces.css     .panel, .card glass; overlays: .scrim .drawer .palette .toast
  controls.css     .button .segmented .field .input kbd
  data.css         tables, .stats, .cards, .badge, .insight, .ladder, .status, .skeleton, heat cells
  navigation.css   .tabs, .section-nav
  charts.css       .chart-box .chart .readout .chart-tools .legend, SVG plots
  charts.js        chart theme for lightweight-charts (reads the tokens)
  components.js    DOM builders for pages without a framework
  *.d.ts           types for the two scripts
```

## Using it

**With a bundler** (the Solid app): `@import "../../design/index.css";` and
`import { chartOptions } from "../../design/charts.js";`.

**Static page** (`analytics/page.py`): inlines `index.css` with each `@import`
expanded and the fonts as data URIs, then `charts.js` and `components.js` with
`export` removed. That is why both scripts keep to top-level declarations. The
page's own CSS and script come after, so they can override and call the kit.

**A new UI**: import `index.css`, set `<html data-theme="…">`, and use the class
names below. Add `charts.js` if it draws lightweight-charts.

## Themes

`data-theme` on `<html>`: `one-dark` (also the default with no attribute),
`midnight`, `obsidian`, `aurora`, `light`. A theme overrides only the tokens it
changes. Charts read tokens through `token(name)` when they are built, so a
theme change means rebuilding them.

## Tokens

| Group | Tokens |
|---|---|
| Surface | `--bg` `--glass` `--glass-strong` `--glass-edge` `--glass-shadow` `--raised` `--border` `--grid` `--blur` `--light-1..3` |
| Text | `--text` `--strong` `--muted` |
| Colour | `--accent` `--on-accent` `--positive` `--negative` `--warning` `--series-1..6` |
| Type | `--sans` `--mono` |
| Space and shape | `--s1 --s2 --s3 --s4 --s6` (4, 8, 12, 16, 24px) `--radius` `--radius-small` |

Colour tokens that charts use (`accent`, `positive`, `negative`, `warning`,
`muted`, `series-*`) are always `#rrggbb`, so `alpha(hex, opacity)` works on them.

## Components

| Class | Markup |
|---|---|
| `.panel` | `.panel-head` (`h2`, `.hint`) then `.panel-body`; `details.panel` folds |
| `.cards` / `.card` | `.card-label`, `.card-value` (+ `positive` `negative` `warn`), `.card-note` |
| `table.stats` | rows of `th` label, `td.num` value (+ tone), `td.note`; `tr.sub` indents |
| `table` | `.table-scroll` wrapper; `th.num` / `td.num` right-align; `td.best`, `tr.clickable` |
| `.heat-positive` `.heat-negative` | set `--heat: 8%…46%` on the cell |
| `.button` | `.primary` `.danger` `.small`; `[aria-pressed]`; `.segmented` groups them |
| `.field` | label `span` + `input` / `select` |
| `.badge` `.insight` `.ladder` | tone class `positive` `negative` `warn` on each |
| `.tabs` `.tab` | `[aria-selected="true"]` marks the current one |
| `.chart-box` | `.chart` (`.tall` `.short`), `.readout`, `.chart-tools`, `.legend` |
| `.grid-2` `.grid-4` `.stack` `.row` | layout helpers |

Tone classes: `.positive` `.negative` `.warn` `.muted`; `.num` for mono figures.

## Scripts

`charts.js`: `token(name)`, `alpha(hex, opacity)`, `seriesColor(i)`,
`areaColors(hex)`, `candleColors()`, `chartOptions(overrides)`.

`components.js`: `el`, `panel`, `cards`, `stats`, `dataTable`, `monthlyGrid`,
`distribution`, `percent`, `tone`, `textTone`. They build the same markup the
Solid components in `ui/src/ui.tsx` render.

## Rules

- A colour, font or spacing value appears here or nowhere. A page that needs a
  one-off colour uses a token, with `alpha()` for transparency.
- Page CSS (`ui/src/styles.css`, `analytics/assets/*.css`) holds only what is
  particular to that page: its shell and its chart sizes.
- Adding a component means adding its class to the right file here and, if
  pages without a framework need it, a builder in `components.js`.
- Write only the standard `backdrop-filter`; the app's build adds the prefix.
