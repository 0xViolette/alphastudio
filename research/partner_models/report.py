"""One page from the saved results: reports/partner-models/index.html.

    uv run python -m research.partner_models.report

The words are in page/index.html; the figures come from the results the other modules saved, and from three daily series."""

from __future__ import annotations

import json
from pathlib import Path
from string import Template

import numpy as np

from analytics import page
from research.partner_models import bar, combine, unseen
from research.partner_models.combine import GOLD, OPEN
from research.partner_models.inputs import WORK
from workspace import ROOT

PAGE, OUT = Path(__file__).parent / "page", ROOT / "reports" / "partner-models" / "index.html"
GROUPS = {"stocks": "Ranking F&O shares with a model", "leads": "The two simple rules", "nifty": "Forecasting NIFTY with a model",
          "neuro": "neurotrader’s ideas on NIFTY"}


def tries() -> list[dict]:
    """Every try with its Sharpe before and after costs, in the years for choosing and in the later ones."""
    out = []
    for group in GROUPS:
        for file in sorted((WORK / f"{group} second").glob("*.json"), key=lambda f: int(f.stem.split()[0])):
            early, late = WORK / f"{group} choose" / file.name, json.loads(file.read_text())
            first = json.loads(early.read_text()) if early.exists() else {}
            out.append({"group": group, "name": file.stem, "chosen on": first.get("sharpe"), "before costs": late["gross sharpe"],
                        "later": late["sharpe"], "double": late["double"]})
    return out


def alone(r: np.ndarray, period: tuple[str, str]) -> list[float]:
    a = bar.alone(r, period)
    return [a["return"], a["sharpe"], a["fall"]]


def main() -> None:
    saved = lambda name: json.loads((WORK / f"{name}.json").read_text())  # noqa: E731
    c, o, g = np.nan_to_num(bar.chandelier()), combine.whole(OPEN), combine.whole(GOLD)
    accounts = {"alone": c, "short": c + o, "gold": c + g, "both": c + o + g}
    w = bar.window(bar.SECOND)
    years = {str(y): bar.window((f"{y}-01-01", f"{y}-12-31")) for y in range(2022, 2027)}
    data = {
        "lines": {"days": [str(d) for d in bar.days()[w]], "series": {k: np.cumprod(1 + r[w]).round(4).tolist() for k, r in accounts.items()}},
        "accounts": {k: alone(r, bar.SECOND) for k, r in accounts.items()},
        "partners": {"short": alone(o, bar.SECOND), "gold": alone(g, bar.SECOND)},
        "years": {y: {k: float(r[s].sum()) for k, r in {"alone": c, "short": o, "gold": g, "both": c + o + g}.items()} for y, s in years.items()},
        "months": saved("check 2026")["return % by month"], "2026": saved("check 2026"), "opening": saved("check opening"),
        "gold": saved("check gold"), "combine": saved("combine"), "mix": saved("check mix"), "trades": saved("check trades"),
        "tries": tries(), "groups": GROUPS,
        "shuffle": [json.loads(f.read_text()) for f in sorted((WORK / "neuro shuffle").glob("*.json"))],
        "until": str(unseen.LAST)}
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(Template((PAGE / "index.html").read_text()).substitute(
        CSS=page.kit_css() + (PAGE / "page.css").read_text(), JAVASCRIPT=page.kit_js() + (PAGE / "page.js").read_text(),
        CHART_LIBRARY=(page.PACKAGE / "assets" / "lightweight-charts.js").read_text(), DATA=page.json_script(data)))
    print(OUT.relative_to(ROOT), f"{OUT.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
