import math
from datetime import datetime, timedelta

import numpy as np

from analytics.backtest import Bar, BacktestResult, Fill


def account_bars():
    def bar(stamp, close, fills=()):
        return Bar(datetime.fromisoformat(stamp), close, tuple(fills))

    return [
        bar("2024-01-01 10:00", 105, [Fill(1, 100, 200, 20, "LE")]),
        bar("2024-01-01 11:00", 110, [Fill(-1, 110, 100, 5, "2NL")]),
        bar("2024-01-02 10:00", 95, [Fill(-1, 95, 200, 10, "SE")]),
        bar("2024-01-02 11:00", 90),
        bar("2024-01-02 12:00", 85, [Fill(1, 85, 100, 5, "2NS")]),
    ]


def engine_result(bars, **observations):
    """The engine columns a run over `bars` would give, with these observations."""
    columns = {"close": np.array([bar.close for bar in bars], dtype=float)}
    columns.update({f"obs.{name}": np.asarray(values, dtype=float) for name, values in observations.items()})
    return BacktestResult(columns, [], bars)


def rich_bars(sessions=90):
    """A wavy price path over three-bar sessions, with long and short round trips."""
    bars, price, start = [], 100.0, datetime(2024, 1, 1, 10)
    for day in range(sessions):
        for hour in range(3):
            price *= 1 + 0.004 * math.sin(day * 1.7 + hour) + 0.0006
            fills = []
            if hour == 0 and day % 5 == 0:
                fills.append(Fill(1, price, 10, 2, "LE"))
            if hour == 2 and day % 5 == 2:
                fills.append(Fill(-1, price, 10, 2, "LX"))
            if hour == 1 and day % 7 == 3:
                fills.append(Fill(-1, price, 6, 1.5, "SE"))
            if hour == 2 and day % 7 == 5:
                fills.append(Fill(1, price, 6, 1.5, "SX"))
            bars.append(Bar(start + timedelta(days=day, hours=hour), price, tuple(fills)))
    return bars
