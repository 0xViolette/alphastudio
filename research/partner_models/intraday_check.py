"""Is the intraday try real? The same picks, entered at minute prices after the open instead of at the opening print.

    uv run --with scikit-learn python -m research.partner_models.intraday_check"""

from __future__ import annotations

import numpy as np
import polars as pl

from research.partner_models import inputs, stocks
from research.partner_models.inputs import WORK
from workspace import MARKET

ENTRIES = [555, 556, 557, 560, 565, 575]  # minutes of the day: 09:15 is 555
LAST = 915  # 15:15


def one(path) -> pl.DataFrame:
    """Opening prices of [ENTRIES] and [LAST] for one share, 2017 on."""
    minute = pl.col("Date").dt.hour().cast(pl.Int32) * 60 + pl.col("Date").dt.minute()
    return (pl.scan_parquet(path).select("Date", "Open", "Volume").with_columns(m=minute)
            .filter(pl.col("m").is_in([*ENTRIES, LAST]), pl.col("Date").dt.year() >= 2017, pl.col("Volume") > 0)
            .select(key=pl.lit(path.stem), date=pl.col("Date").dt.date(), m="m", open=pl.col("Open").cast(pl.Float64)).collect())


def minutes() -> pl.DataFrame:
    file = WORK / "entry minutes.parquet"
    if not file.exists():
        parts = [one(path) for path in sorted((MARKET / "nse/equity-backfill/1m").glob("*.parquet"))]
        pl.concat(parts).pivot("m", index=["key", "date"], values="open", aggregate_function="last").write_parquet(file)
    return pl.read_parquet(file)


def prices(at: tuple[int, ...]) -> dict[int, np.ndarray]:
    """D x N for each minute of the day in [at]."""
    f = inputs.known()
    days, place = f.panel.days, {k: n for n, k in enumerate(f.panel.keys)}
    t = minutes().filter(pl.col("key").is_in(list(place)))
    d = np.searchsorted(days, t["date"].to_numpy().astype("datetime64[D]"))
    n = np.array([place[k] for k in t["key"]])
    ok = days[np.minimum(d, len(days) - 1)] == t["date"].to_numpy().astype("datetime64[D]")
    out = {}
    for m in at:
        out[m] = np.full(f.panel.value.shape, np.nan)
        out[m][d[ok], n[ok]] = t[str(m)].to_numpy()[ok]
    return out


def main() -> None:
    days, price = inputs.known().panel.days, prices((*ENTRIES, LAST))
    _, _, picks = stocks.intraday_picks()
    use = (days[picks[:, 0]] >= np.datetime64("2018-01-01")) & (days[picks[:, 0]] <= np.datetime64("2020-12-31"))
    at, share, sign = picks[use].T
    whole = sign * (1 / stocks.opens()[at, share] - 1)
    known = np.isfinite(price[LAST][at, share]) & np.isfinite(np.stack([price[m][at, share] for m in ENTRIES])).all(0)
    print(f"{len(at)} picks 2018-2020, {known.sum()} with all minutes; daily open to close: {1e4 * np.nanmean(whole[known]):.1f} bp a trade")
    for m in ENTRIES:
        earned = sign * (price[LAST][at, share] / price[m][at, share] - 1)
        print(f"enter {m // 60:02d}:{m % 60:02d}, leave 15:15: {1e4 * np.nanmean(earned[known]):6.1f} bp a trade before costs")


if __name__ == "__main__":
    main()
