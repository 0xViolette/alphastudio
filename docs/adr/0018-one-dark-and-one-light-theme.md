# Glass over clear panels, in dark and light

Decided on 12 Dec 2026, to settle the look of every UI: the analytics app, the live monitor and the exported HTML reports. The first look (violet, Inter, boxed panels) read as a template and gave way the same evening to **Porcelain**, black and white in Geist, amended on 13, 17 and 20 Dec. **Replaced on 21 Dec 2026** by the look below, chosen from a gallery of themes and layouts on real data (20 Dec) and moved into the project the next morning. The file keeps its name so links to it hold.

- **The problem:** Porcelain was quiet but flat, and its layout mixed live runs and backtests on one page. The look wanted was professional, with frosted, translucent glass, a soft light behind the page and no pictures.
- **The look is Sisyphus Research's:** two materials. Clear panels hold content; glass floats over them and holds controls. Colour only where it means something.

- **Themes: dark and light, in thirteen palettes.** A palette (`data-palette` on `<html>`) is a background light, the ink on it and its own type and corners: Graphite, Blue hour, Ember, Garnet, Deep water, Basalt, Monsoon, Sandstone, Cobalt, Dusk, Terminal, Northern and One Dark (base `#101216`, a shade darker than Ghostty's one-dark-darkened). **Blue hour is the opening palette.** Dark or light starts from the computer's setting; the theme button in the top bar picks either, or the system again, and a palette. Both are remembered per browser (`theme`, `palette`) and set before the first paint (`ui/index.html`), so a page never flashes another.

- **Layout:**
  - A top bar: the wordmark at the left, **Live runs | Backtests** in the middle, search (⌘K), the theme button and New backtest at the right. There is no sidebar for moving around.
  - Home is a launcher: one field that opens anything, and the places gone to most. It looks like neither the live page nor the backtests page.
  - Backtests are a block per strategy: its name and the columns' names stay in view while its runs scroll, each row led by the run's label. An open backtest's section, strategy and time sit above its title and open a menu of every other run.
  - A backtest's report leads with CAGR, Sharpe and max drawdown, large; no total-return headline. Then its chapters, read by scrolling.
  - **One live page.** Its candlestick chart fills the window, beneath the top bar and a docked sidebar like an editor's. The sidebar holds the position, the stop, and realised, net and max drawdown, over the chart on clearer glass; its edge drags. The series price stands large at the chart's top left. Every observation is plotted; the legend starts folded. A day picker chooses the session, or all. A round arrow at the bottom right goes down to the events, daily P&L, equity, costs and fills.
  - A panel over the chart folds to one slim line by the arrow at its corner; H or ⌘K folds or opens them all. Every visit starts with them open. The status strip folds to one word and opens itself while something is wrong.
  - A small capsule at the page's foot appears only while there is something to say: what the pointer is on in Debug, and the jobs running.

- **Words:** trading terms (max drawdown, never "worst fall"). A P&L always says which it is: day, unrealised, realised or net; day P&L is never shown large. UI text is short and does not hedge: caveats go in conversation, not on the page.

- **Surfaces:**
  - Panels are clear (`--surface`, with a hairline `--edge`): only the page's still light lies behind them, so they need no blur.
  - Glass (`--glass`, `--frost`, `--rim`) floats: the top bar, tabs, the chart's readout, menus, the command palette, drawers and toasts. Menus and dialogs hold words over words, so theirs is thicker (`--glass-thick`). The top bar, tabs and menus also bend what is behind them at their rim, with `@surdeddd/liquidglass` where the browser can (Chrome and others built on it); elsewhere the plain frost stands.
  - The live sidebar is clearer glass (`--glass-clear`, `--frost-clear`), so the chart beneath reads as one, and its small words take the stronger ink.
  - Small pieces over the live chart (the readout, legend, status strip, folded lines, the down arrow) take the dense tint without blur: a blur there is worked out again with every frame of the chart.
  - With reduced transparency asked for, every surface is solid.
  - Charts have no frame and no vertical grid. Tables are hairline rows. Monthly returns are tiles shaded by size.

- **Corners:** set by the palette, 10–22px for panels and glass (`--radius`), 8px for buttons and inputs (`--radius-small`), and capsules for fields and pills (`--capsule`).

- **Colour:** the ink is the only accent (`--accent`). Green, red and amber only ever mean up, down and a warning. Six series colours tell chart lines apart; a seventh line starts them again, dashed. Pages define no colours of their own (`ui/design/README.md`), and the colours charts use (`accent`, `positive`, `negative`, `warning`, `muted`, `series-*`) are always `#rrggbb`.

- **Type:** the computer's own interface font (San Francisco on a Mac), with Geist bundled as the fallback; a palette may set its own (Terminal is Geist Mono). Figures use tabular digits.

- **The name:** a text wordmark, "Sisyphus Research" with "AlphaStudio" beneath it, at the left of the top bar, in the browser tab's title and at the head of every exported report. There is no logo.

- **Changing it:** a new palette, colour, typeface or radius, or glass where there was none, changes this ADR first.

- **Cost:**
  - One package for the glass, `@surdeddd/liquidglass`.
  - Glass costs frames on a slow graphics chip, so the page keeps it off what redraws often (above), and every 2D canvas is drawn by the processor (`ui/src/canvas.ts`): on this laptop's Intel graphics a chart canvas cost ~1 ms a frame on the chip.
  - Exported reports carry the kit's frost but not the bent rim, and no palette yet: they use the base tokens in dark or light.
  - A theme or palette saved under an old name is ignored, so that browser starts from the defaults again.
  - Reports already saved under `reports/backtests/` keep the look they were built with until the backtest is run again.
