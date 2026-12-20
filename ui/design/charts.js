// Chart theme for lightweight-charts. It reads the kit's CSS tokens, so charts
// follow the page's theme; rebuild or re-apply them when data-theme changes.
//
// This file is plain ES. Static pages inline it with the `export` keywords
// removed (analytics/page.py), so keep it to top-level declarations.

let tokens = new Map();
let tokensOf;

/** The resolved value of a CSS token, e.g. token("muted"). Each is read once for a theme and palette: reading one
    makes the browser settle the whole page's styles first. */
export function token(name) {
  const { theme, palette } = document.documentElement.dataset;
  if (tokensOf !== `${theme} ${palette}`) {
    tokens = new Map();
    tokensOf = `${theme} ${palette}`;
  }
  if (!tokens.has(name)) tokens.set(name, getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim());
  return tokens.get(name);
}

/** A "#rrggbb" token with transparency, for canvas charts that cannot read CSS. */
export function alpha(hex, opacity) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${n >> 16}, ${(n >> 8) & 255}, ${n & 255}, ${opacity})`;
}

/** The six series tokens in order: seriesToken(0) is "series-1". */
export const seriesToken = index => `series-${(index % 6) + 1}`;
export const seriesColor = index => token(seriesToken(index));

/** A price format with [digits] decimals and the thousands separators the charts' own lacks: "28,163,462". */
export function numberFormat(digits) {
  const { format } = new Intl.NumberFormat(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits });
  return { type: "custom", minMove: 10 ** -digits, formatter: format };
}

/** Line and area colours for one series: the line, and a faint fill beneath it. */
export function areaColors(hex) {
  return { lineColor: hex, topColor: alpha(hex, 0.18), bottomColor: alpha(hex, 0.02) };
}

/** Colours for up/down candles and the markers drawn over them. */
export function candleColors() {
  const up = token("positive");
  const down = token("negative");
  return { upColor: up, downColor: down, wickUpColor: up, wickDownColor: down };
}

/**
 * Options for createChart: transparent so the page shows through, no frame and no vertical grid, the
 * kit's typeface with tabular figures, and token colours. `overrides.timeScale` and `overrides.layout`
 * are merged into the defaults, anything else replaces them.
 */
export function chartOptions(overrides = {}) {
  const { timeScale, layout, ...rest } = overrides;
  const crosshairLine = { color: token("muted"), labelBackgroundColor: token("accent") };
  return {
    autoSize: true,
    layout: {
      background: { color: "transparent" },
      textColor: token("muted"),
      fontFamily: token("mono"),
      fontSize: 11,
      attributionLogo: false,
      panes: { separatorColor: token("border") },
      ...layout,
    },
    grid: { vertLines: { visible: false }, horzLines: { color: token("grid") } },
    crosshair: { vertLine: crosshairLine, horzLine: crosshairLine },
    rightPriceScale: { borderVisible: false },
    // a tiny minimum spacing lets fitContent show 100k+ bars at once; a resize (fullscreen, a wider
    // window) keeps the same bars in view instead of adding empty space beside them
    timeScale: { borderVisible: false, timeVisible: true, secondsVisible: false, minBarSpacing: 0.001, lockVisibleTimeRangeOnResize: true, ...timeScale },
    ...rest,
  };
}
