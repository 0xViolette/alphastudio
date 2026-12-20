# Design kit

The one place AlphaStudio's look is defined: Sisyphus Research's glass over clear
panels, in dark and light and thirteen palettes, settled in ADR 0018
(`docs/adr/0018-one-dark-and-one-light-theme.md`), which a change to a palette,
colour, typeface or radius amends first. The Solid app (`ui/`), the exported
HTML reports (`analytics/templates/`) and any future UI import it; none of them
define colours, fonts or component styles of their own. It has no dependencies
and does not know about Solid, Python or this repository. Its icons are Lucide's
(ISC, `LICENSE-Lucide.txt`), copied in as path data.

```
ui/design/
  index.css        imports everything below, in order
  fonts.css        Geist Sans and Geist Mono variable @font-face, files and licence in fonts/
  tokens.css       what every palette shares, in dark and light: colours, surfaces, spacing, radii, fonts
  palettes.css     the thirteen palettes (data-palette), each in dark and light
  base.css         reset, typography, tone utilities
  layout.css       .topbar, .page (.wide), .page-header, .eyebrow, .wordmark
  surfaces.css     .panel (open sections, .folds), grids; frosted overlays: dialog.drawer, dialog.palette, .menu, .toast
  controls.css     .button .segmented .field .input kbd, svg.icon .theme-icon
  data.css         tables, .stats, table.monthly, .cards (.lead), .chips, .badge, .insight, .ladder, .status, .skeleton
  navigation.css   .tabs, .section-nav
  charts.css       .chart-box .chart .readout .chart-readout .chart-tools .legend
  charts.js        chart theme for lightweight-charts (reads the tokens)
  components.js    DOM builders for pages without a framework
  montecarlo.js    the Monte Carlo charts, on lightweight-charts
  *.d.ts           types for the scripts
```

## Using it

**With a bundler** (the Solid app): `@import "../design/index.css";` and
`import { chartOptions } from "../design/charts.js";`.

**Static page** (`analytics/page.py`): inlines `index.css` with each `@import`
expanded and the fonts as data URIs, then the three scripts as one, with their
imports of each other and `export` removed. That is why the scripts keep to
top-level declarations, and import only each other. The page's own CSS and
script come after, so they can override and call the kit.

**A new UI**: import `index.css`, set `<html data-theme="…">`, and use the class
names below. Add `charts.js` if it draws lightweight-charts.

## Themes

`data-theme` on `<html>`: `dark` (also the default with no attribute) or
`light`, which overrides only the tokens it changes. `data-palette` picks one of
the palettes in `palettes.css`; with none, the base tokens stand (the exported
reports). Pick the theme with `themeSwitch(button, redraw)` on a static page; the
Solid app has its own in `ui/src/theme.ts`, which keeps the choices under the
`theme` and `palette` keys, and `ui/index.html` sets both before the first paint.
Charts read tokens through `token(name)`, read once per theme and palette, so a
change means rebuilding them.

Two materials. Panels hold content and are clear (`--surface`, a hairline
`--edge`): only the page's still light (`--glow` over `--bg`) lies behind them.
Glass floats over them and holds controls: `.topbar` `.tabs` `.section-nav`
`.readout` `.menu` `.palette` `.drawer` `.toast` and `.glass`, frosted with
`--glass`, `--frost` and `--rim`; menus and dialogs take `--glass-thick`. Where
the computer asks for less transparency, every surface is solid.

## Tokens

| Group | Tokens |
|---|---|
| Surface | `--bg` `--glow` `--surface` `--edge` `--raised` `--border` `--grid` `--shadow` |
| Glass | `--glass` `--glass-thick` `--glass-clear` `--frost` `--frost-clear` `--rim` `--sheen` (the tint the bent rim takes) |
| Text | `--text` `--strong` `--muted` `--faint` (rules and hints, not text to read) |
| Colour | `--accent` `--on-accent` `--positive` `--negative` `--warning` `--series-1..6` |
| Type | `--sans` (the computer's interface font, Geist as fallback; a palette may set its own) `--head` `--mono` |
| Space and shape | `--s1 --s2 --s3 --s4 --s6 --s8 --s12` (4, 8, 12, 16, 24, 32, 48px) `--radius` (set by the palette) `--radius-small` `--capsule` `--ease` |

Colour tokens that charts use (`accent`, `positive`, `negative`, `warning`,
`muted`, `series-*`) are always `#rrggbb`, so `alpha(hex, opacity)` works on them.

## Components

| Class | Markup |
|---|---|
| `.panel` | `.panel-head` (`h2`–`h4`, `.hint`) then `.panel-body`; `details.panel` folds, `level` selects its heading, put multiple folds in `.folds` |
| `.chapters`, `.hero`, `.chapter-head` | a page read by scrolling: the hero, then chapters set apart by space; with `.figure` (one per page), `.title` and `.lede` |
| `.cards` / `.card` | one responsive outlined metrics strip with internal dividers; `.card-label`, `.card-value` (+ `positive` `negative` `warn`), `.card-note`; `.cards.lead` enlarges the first four |
| `table.stats` | rows of `th` label, `td.num` value (+ tone), `td.note`; `tr.sub` indents |
| `table` | `.table-scroll` wrapper (its values never wrap, but `td.breaks` may at a `<wbr>`); `th.num` / `td.num` right-align; `th.sortable > button`; `td.best`, `tr.clickable` |
| `table.monthly` | years by months as tiles; `.heat-positive` `.heat-negative` cells with `--heat: 8%…46%` |
| `.chips` `.chip` | short facts in a row: a label and its value in `strong` or `b` |
| `.button` | a hairline outline; `.primary` (solid ink) `.quiet` (no outline until hovered) `.danger` `.small` `.icon` (square); `[aria-pressed]`; `.segmented` groups them |
| `.field` | label `span` + `input` / `select`, or + `label.check` (a checkbox and its words) |
| `.badge` `.insight` `.ladder` | tone class `positive` `negative` `warn` on each |
| `.tabs` `.tab` | links in a `nav`; `aria-current="page"` marks the one shown |
| `.chart-box` | `.chart` (`.tall` `.short` `.large`), `.readout`, `.chart-tools`, `.legend` (`.legend-group` of a `.legend-title` button and `.legend-item` buttons; `i.band` for a band's swatch) |
| `.legend.valued` | a legend whose items carry their value at the pointer (`.legend-value`), its groups running on as one list |
| `.visually-hidden` | words for screen readers where the page already shows them another way |
| `.chart-readout` | the line under a chart saying what the pointer is on |
| `dialog.drawer` `dialog.palette` | opened with `showModal()`; the backdrop dims and blurs the page |
| `.menu` | a popover list (`input`, `h3` groups, `ul` of links) under the control that opens it |
| `svg.icon` | from `icon(name)`: 16px, stroked in the text colour |
| `.topbar` | the bar along the top: `.wordmark` at the left, `.topbar-end` at the right |
| `.wordmark` | `strong` the firm's name, then `span` the tool's |
| `.grid-2` `.grid-4` `.stack` (`.loose`) `.row` | layout helpers |

Tone classes: `.positive` `.negative` `.warn` `.muted`; `.num` for tabular figures.

## Scripts

`charts.js`: `token(name)`, `alpha(hex, opacity)`, `seriesColor(i)`, `numberFormat(digits)`,
`areaColors(hex)`, `candleColors()`, `chartOptions(overrides)`.

`components.js`: `el`, `panel`, `cards`, `stats`, `dataTable`, `scrollable`, `monthlyGrid`,
`distribution`, `percent`, `tone`, `textTone`, `icon` (`sun`, `moon`, `plus`, `search`, `chevron-down`),
`themeIcon`, `themeSwitch`. They build the same markup the
Solid components in `ui/src/ui.tsx` render.

`montecarlo.js`: `fanChart`, `histogram`, `riskReturn`, `autocorrelation`,
`sensitivity`, each `(library, element, options)`: it fills the element with a
legend, the chart and a readout, and returns a function that empties it. The
library is passed in because the kit cannot import it: a static page passes the
`LightweightCharts` global, the app the npm module's functions
(`ui/src/montecarlo/charts.tsx`). Also `lakhs` and `pct` for their figures.

## Rules

- A colour, font or spacing value appears here or nowhere. A page that needs a
  one-off colour uses a token, with `alpha()` for transparency.
- Page CSS (`ui/src/styles.css`, `analytics/assets/*.css`) holds only what is
  particular to that page: its shell and its chart sizes.
- Adding a component means adding its class to the right file here and, if
  pages without a framework need it, a builder in `components.js`.
- Write only the standard `backdrop-filter`; the app's build adds the prefix.
