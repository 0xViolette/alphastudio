"""Independent replay of executed shorts and delayed fills from minute data."""

import numpy as np
import polars as pl
from polars import col as c

from research.intraday_ml.panel import CACHE
from research.opening_range.fetch import DIRECTORY
from research.opening_range.tape import EXIT, grid


def replay(b):
    dest = CACHE / "breakdown_replay.parquet"
    if dest.exists():
        result = b.join(pl.read_parquet(dest), on=["symbol", "date"], how="left")
        if not result.filter(c("enter") >= 0)["exit_vol"].null_count():
            return result
    rows = []
    for key, chunk in b.filter(c("enter") >= 0).sort("date").partition_by("symbol", as_dict=True).items():
        days = chunk["date"].to_numpy().astype("datetime64[D]").astype("int64")
        o, h, l, _, v = grid(DIRECTORY / (key[0] + ".parquet"), days)
        for i, r in enumerate(chunk.iter_rows(named=True)):
            scale = r["price"] / o[i, 0]
            scale = 1.0 if abs(scale - 1) < 0.003 else scale
            trigger = l[i, :5].min() * scale
            first = np.flatnonzero((v[i, 6:EXIT] > 0) & (l[i, 6:EXIT] * scale <= trigger))[0] + 6
            assert first == r["enter"]
            stopdist = r["atr"] * 0.5
            out = {"date": r["date"], "symbol": key[0]}
            for delay in [0, 1]:
                prints = np.flatnonzero(v[i, first + delay : EXIT] > 0)
                if not len(prints):
                    out.update(later_price=None, later_cover=None, later_volume=None, later_exit_vol=None)
                    continue
                start = first + delay + prints[0]
                px = o[i, start] * scale
                if delay == 0:
                    px = min(px, trigger)
                stop = px + stopdist
                hit = np.flatnonzero(h[i, start:EXIT] * scale >= stop)
                if len(hit):
                    end = hit[0] + start
                    cover = stop if end == start else max(stop, o[i, end] * scale)
                else:
                    prints = np.flatnonzero(v[i, EXIT:] > 0)
                    if not len(prints):
                        end = -1
                        cover = r["fallback"] * 1.05
                    else:
                        end = prints[0] + EXIT
                        cover = o[i, end] * scale
                if delay == 0:
                    np.testing.assert_allclose([trigger, px], [r["trigger"], r["entry"]])
                    if end >= 0:
                        np.testing.assert_allclose([cover, end], [r["exit50"], r["time50"]])
                    out.update(exit_vol=v[i, end] / scale if end >= 0 else 0.0)
                else:
                    out.update(
                        later_price=px,
                        later_cover=cover,
                        later_volume=v[i, start] / scale,
                        later_exit_vol=v[i, end] / scale if end >= 0 else 0.0,
                    )
            rows.append(out)
    x = pl.DataFrame(rows, infer_schema_length=None)
    x.write_parquet(dest)
    return b.join(x, on=["symbol", "date"], how="left")


def delayed(a):
    return a.filter(c("later_price").is_not_null()).with_columns(
        entry=c("later_price"), exit50=c("later_cover"), print_vol=c("later_volume"), exit_vol=c("later_exit_vol")
    )
