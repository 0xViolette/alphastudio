"""One page from the saved results: reports/equities/index.html.

    uv run python -m research.equities.report

It computes nothing new. The words are in page/index.html, the figures come from reports/equities/results."""

from __future__ import annotations

import json
import math
import os
from pathlib import Path
from string import Template

import numpy as np

from analytics import page
from research.equities import evaluation, stats
from research.equities.evaluation import FAMILIES, SINGLES
from workspace import ROOT

PAGE, OUT = Path(__file__).parent / "page", ROOT / "reports" / "equities" / "index.html"
MARKETS = {"NIFTY 50": "nifty", "NIFTY 500": "market"}


def rounded(x):
    """[x] with floats cut to five digits and blanks as null, so the page stays small and valid."""
    if isinstance(x, dict):
        return {str(k): rounded(v) for k, v in x.items()}
    if isinstance(x, (list, tuple, np.ndarray)):
        return [rounded(v) for v in x]
    if isinstance(x, (float, np.floating)):
        return float(f"{x:.5g}") if math.isfinite(x) else None
    return x.item() if isinstance(x, np.generic) else x


class Results:
    def __init__(self):
        self.folder = ROOT / "reports" / "equities" / "results" / evaluation.until()
        market = np.load(self.folder / "market.npz")
        self.days = market["days"].astype(int).astype("datetime64[D]")
        self.market = {name: market[key].astype(float) for name, key in MARKETS.items()}
        self.cash = market["cash"].astype(float)
        self.week_ends = np.flatnonzero(np.diff((self.days.astype(int) + 3) // 7, append=1 << 30))

    def table(self, name: str) -> dict:
        path = self.folder / f"{name}.json"
        return json.loads(path.read_text()) if path.exists() else {}

    def series(self, name: str) -> dict[str, np.ndarray]:
        path = self.folder / f"{name}.npz"
        return {k: v.astype(float) for k, v in np.load(path).items()} if path.exists() else {}

    def weekly(self, returns: np.ndarray) -> list[float]:
        """What one rupee became by each week's end; blank until the series starts."""
        started = np.flatnonzero(returns)[0]
        growth = np.where(np.arange(len(returns)) >= started - 1, np.cumprod(1 + np.nan_to_num(returns)), np.nan)
        return growth[self.week_ends]

    def calendar(self, returns: np.ndarray) -> dict[str, list]:
        used = slice(int(np.flatnonzero(returns)[0]), None)
        (months, by_month), (years, by_year) = (stats.periods(returns[used], self.days[used], unit) for unit in "MY")
        return {"values": [{"year": int(m.astype(int) // 12 + 1970), "month": int(m.astype(int) % 12 + 1), "value": v}
                           for m, v in zip(months, by_month)],
                "annual": [{"year": int(y.astype(int) + 1970), "value": v} for y, v in zip(years, by_year)]}


def correlations(results: Results, names: list[str]) -> dict:
    """Of the monthly gains of the best fifth over the worst, where both of a pair exist."""
    spread = np.stack([(f := results.series(f"portfolio {n}")["fifths"])[:, -1] - f[:, 0] for n in names])
    months = np.stack([stats.periods(x, results.days, "M")[1] for x in spread])
    known = months != 0
    matrix = [[float(np.corrcoef(a[both], b[both])[0, 1]) if (both := ka & kb).sum() > 24 else None
               for b, kb in zip(months, known)] for a, ka in zip(months, known)]
    return {"names": names, "matrix": matrix}


def histogram(values: np.ndarray, bins: int = 28) -> dict:
    count, edge = np.histogram(values, bins)
    return {"low": edge[0], "high": edge[-1], "count": count}


def gathered() -> dict:
    r = Results()
    portfolios = {path.stem.removeprefix("portfolio "): r.table(path.stem) for path in sorted(r.folder.glob("portfolio *.json"))}
    strategies = [name for name in portfolios if name not in SINGLES]
    lines = {name: r.weekly(x) for name, x in r.market.items()}
    calendars = {name: r.calendar(x) for name, x in r.market.items()}
    lines["All eligible shares"] = r.weekly(r.series("universe")["net"])
    calendars["All eligible shares"] = r.calendar(r.series("universe")["net"])
    signals = {}
    for name, table in portfolios.items():
        saved = r.series(f"portfolio {name}")
        spread = saved["fifths"][:, -1] - saved["fifths"][:, 0]
        signals[name] = {"family": SINGLES[name][0] if name in SINGLES else "Family", "spread": table["spread"],
                         "decay": saved["decay"][::3], "line": r.weekly(spread), "portfolio": table["portfolio"]}
        if name in strategies or SINGLES[name][0] == "Control":
            lines[name], calendars[name] = r.weekly(saved["net"]), r.calendar(saved["net"])
            lines[f"{name}, hedged"], calendars[f"{name}, hedged"] = r.weekly(saved["hedged"]), r.calendar(saved["hedged"])
    s = evaluation.setting()
    indices = {name: evaluation.measured(x, r.series("universe")["net"]) for name, x in r.market.items()}
    order = [n for f in [*FAMILIES, "Control"] for n, (family, _) in SINGLES.items() if family == f and n in portfolios]
    robust = {name: r.table(f"robustness {name}") | {
        "histogram": {k.removeprefix("random cagr "): histogram(v) for k, v in r.series(f"robustness {name}").items()}}
        for name in strategies if r.table(f"robustness {name}")}
    return {
        "until": str(r.days[-1]), "periods": {p: evaluation.PERIODS[p] for p in s.periods()},
        "weeks": [str(d) for d in r.days[r.week_ends]], "lines": lines, "calendars": calendars,
        "families": [f for f in FAMILIES if f in portfolios], "strategies": strategies, "signals": signals, "indices": indices,
        "universe": r.table("universe"), "universe with accounts": r.table("universe with accounts"),
        "correlation": correlations(r, [f for f in FAMILIES if f in portfolios] + order),
        "choices": {name: table for name in strategies if (table := r.table(f"choices {name}"))},
        "robustness": robust, "parts": r.table("parts"), "mix": r.table("mix"), "checks": r.table("checks"),
        "after": r.table("after")}


def main() -> None:
    os.environ.setdefault(evaluation.SWITCH, max(p.name for p in (ROOT / "reports" / "equities" / "results").iterdir()))
    OUT.write_text(Template((PAGE / "index.html").read_text()).substitute(
        CSS=page.kit_css() + (PAGE / "page.css").read_text(), JAVASCRIPT=page.kit_js() + (PAGE / "page.js").read_text(),
        CHART_LIBRARY=(page.PACKAGE / "assets" / "lightweight-charts.js").read_text(),
        DATA=page.json_script(rounded(gathered()))))
    print(OUT.relative_to(ROOT), f"{OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
