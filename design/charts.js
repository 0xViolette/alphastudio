// Chart theme for lightweight-charts. It reads the kit's CSS tokens, so charts
// follow the page's theme; rebuild or re-apply them when data-theme changes.
//
// This file is plain ES. Static pages inline it with the `export` keywords
// removed (analytics/page.py), so keep it to top-level declarations.

/** The resolved value of a CSS token, e.g. token("muted"). */
export function token(name) {
  return getComputedStyle(document.documentElement).getPropertyValue(`--${name}`).trim();
}

/** A "#rrggbb" token with transparency, for canvas charts that cannot read CSS. */
export function alpha(hex, opacity) {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${n >> 16}, ${(n >> 8) & 255}, ${n & 255}, ${opacity})`;
}

/** The six series tokens in order: seriesToken(0) is "series-1". */
export const seriesToken = index => `series-${(index % 6) + 1}`;
export const seriesColor = index => token(seriesToken(index));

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
 * Options for createChart: transparent so the glass panel shows through, the
 * kit's mono font, and token colours. `overrides.timeScale` and
 * `overrides.layout` are merged into the defaults, anything else replaces them.
 */
export function chartOptions(overrides = {}) {
  const { timeScale, layout, ...rest } = overrides;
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
    grid: { vertLines: { color: token("grid") }, horzLines: { color: token("grid") } },
    rightPriceScale: { borderColor: token("border") },
    // a tiny minimum spacing lets fitContent show 100k+ bars at once
    timeScale: { borderColor: token("border"), timeVisible: true, secondsVisible: false, minBarSpacing: 0.001, ...timeScale },
    ...rest,
  };
}
