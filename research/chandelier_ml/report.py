"""Interactive comparison of single-strategy reruns."""

import json
from pathlib import Path

import pandas as pd

OUT = Path(__file__).resolve().parents[2] / "reports/chandelier_ml"


def build():
    chosen = (OUT / "choice.txt").read_text().strip()
    width = pd.read_csv(OUT / "width_only.csv").set_index("case")
    results = pd.read_csv(OUT / "results.csv")
    paired = pd.read_csv(OUT / "paired.csv")
    years = pd.read_csv(OUT / "years.csv")
    development = pd.read_csv(OUT / "development.csv").pivot(index="policy", columns="market", values="sharpe")
    trial = development.loc[chosen]
    names = {"original": "Original", "early": "Early trail", "wide": "Wide trail", chosen: "ML trail"}
    datasets = {}
    for case, title in [
        ("synthetic", "Synthetic · test"),
        ("futures", "Futures · test"),
        ("double", "1% slippage"),
        ("minute", "Minute fills"),
        ("full", "Synthetic · full"),
    ]:
        d = pd.read_csv(OUT / f"{case}_daily.csv", index_col=0)
        assert list(d) == list(names)
        metrics = {}
        for policy, label in names.items():
            r = results[(results.case == case) & (results.policy == policy)].iloc[0]
            eq = 3000000 + d[policy].cumsum()
            assert abs(eq.iloc[-1] - 3000000 - r.pnl) < 0.01
            yearly = years.loc[(years.case == case) & (years.policy == policy)]
            metrics[label] = {
                "path": (eq / 1e5).round(4).tolist(),
                "yearly": dict(zip(yearly.year.astype(str), yearly.net_return.round(5), strict=True)),
                "sharpe": r.sharpe,
                "cagr": r.cagr,
                "dd": r.dd,
                "trades": int(r.trades),
            }
        intervals = []
        for r in paired[paired.case == case].itertuples():
            intervals.append([names[r.comparison], r.delta_low, r.delta_high])
        datasets[case] = {
            "title": title,
            "width": width.loc[case, ["sharpe", "cagr", "dd"]].to_dict(),
            "dates": d.index.tolist(),
            "metrics": metrics,
            "intervals": intervals,
        }
    data = json.dumps(datasets, allow_nan=False, separators=(",", ":"))
    src = Path(__file__).with_name("template.html").read_text()
    (OUT / "index.html").write_text(
        src.replace("%%DATA%%", data)
        .replace("%%FUT%%", f"{trial.futures:.2f}")
        .replace("%%SYN%%", f"{trial.extrema:.2f}")
    )


if __name__ == "__main__":
    build()
