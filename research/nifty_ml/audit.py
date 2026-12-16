"""Replay invariants, accounting checks, and sensitivity to a few outliers."""

import numpy as np
import pandas as pd
from engine import CAP, OUT
from final import SPEC, returns
from model import Market

from research.opening_range.evaluate import confidence, performance


def audit():
    rows = []
    yearly = []
    for name in ["futures_all", "extrema_all", "futures_test", "extrema_test", "close_test", "minute_test"]:
        instrument = name.split("_")[0]
        k = "extrema" if instrument == "minute" else instrument
        trades = pd.read_csv(OUT / f"{name}_ml_trades.csv", parse_dates=["entry", "exit"])
        daily = pd.read_csv(OUT / f"{name}_daily.csv", index_col=0, parse_dates=True)
        signals = pd.read_csv(OUT / f"{k}_signals.csv", index_col=0, parse_dates=True)
        m = Market(k).candidates(SPEC)
        orders = signals.loc[daily.index[0] : daily.index[-1] + pd.Timedelta(hours=23)]
        np.testing.assert_allclose(trades.pnl.sum(), daily.ml.sum(), atol=0.01)
        # Validate original entries, skipping mechanical re-entries on contract rolls.
        roll = trades.exit_tag.eq("ROLLOVER_SQUAREOFF")
        entry = trades.loc[~roll.shift(fill_value=False)]
        previous = orders.iloc[entry.entry_i - 1]
        assert (previous.index < entry.entry.to_numpy()).all()
        np.testing.assert_array_equal(previous.side, np.where(entry.direction.eq("long"), 1, -1))
        assert previous.force.eq(0).all()
        assert (entry.quantity % 65 == 0).all()
        chain = trades.groupby((~roll).cumsum().shift(fill_value=0)).agg(
            pnl=("pnl", "sum"),
            direction=("direction", "first"),
            entry_i=("entry_i", "first"),
            exit_i=("exit_i", "last"),
        )
        spans = chain.exit_i - chain.entry_i
        assert spans.min() >= 1 and spans.max() <= SPEC.horizon
        if k == "futures":
            for t in entry.itertuples():
                i = m.ix.get_loc(t.entry)
                assert m.ix[i - 1] == orders.index[t.entry_i - 1]
                side = 1 if t.direction == "long" else -1
                trigger = orders.level.iloc[t.entry_i - 1]
                if side == 1:
                    assert m.raw.high.iloc[i] >= trigger - 1e-6
                else:
                    assert m.raw.low.iloc[i] <= trigger + 1e-6
                assert side * (t.entry_price - trigger) >= -1e-6
                assert not m.breaks.iloc[i : i + t.exit_i - t.entry_i + 1].any()
        row = dict(
            run=name,
            mean_bars=spans.mean(),
            median_bars=spans.median(),
            max_bars=spans.max(),
            hit=(chain.pnl > 0).mean(),
            average_win=chain.pnl[chain.pnl > 0].mean(),
            average_loss=chain.pnl[chain.pnl < 0].mean(),
            long=chain.pnl[chain.direction == "long"].sum(),
            short=chain.pnl[chain.direction == "short"].sum(),
            top5_fraction=chain.pnl.nlargest(5).sum() / daily.ml.sum(),
            after_top5=daily.ml.sum() - chain.pnl.nlargest(5).sum(),
            **performance(daily.ml),
        )
        if "trend" in daily:
            frame = pd.DataFrame(
                {"strategy_pnl": daily.ml, "solo_return": returns(daily.trend), "return": returns(daily.ml)}
            )
            ci = confidence(frame)
            row.update(delta_sharpe_low=ci["delta_sharpe_low"], delta_sharpe_high=ci["delta_sharpe_high"])
        print(
            name,
            "long, short, top5, bars",
            *(round(row[j], 3) for j in ("long", "short", "top5_fraction", "mean_bars")),
            flush=True,
        )
        rows.append(row)
        for year, x in daily.groupby(daily.index.year):
            prior = daily.loc[daily.index < x.index[0]].sum()
            yearly.append(dict(run=name, year=year, **(x.sum() / (CAP + prior)).to_dict()))
    pd.DataFrame(rows).to_csv(OUT / "audit.csv", index=False)
    pd.DataFrame(yearly).to_csv(OUT / "yearly.csv", index=False)


if __name__ == "__main__":
    audit()
