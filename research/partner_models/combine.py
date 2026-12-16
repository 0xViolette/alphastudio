"""The second half of the bar for the picks that are good alone, and the six ways of combining them with chandelier.

    uv run python -m research.partner_models.combine"""

from __future__ import annotations

import json

import numpy as np

from research.equities import stats
from research.partner_models import bar, leads, stocks, unseen
from research.partner_models.inputs import WORK

OPEN, GOLD = "2 Rs 100 crore a day", "7 as found"
END = {OPEN: ("2021-10-25", "2025-12-31"), GOLD: bar.SECOND}
TRIED = {OPEN: 54 + 40, GOLD: 54 + 45}  # this study's tries and those of the study that found the lead
PATHS, BLOCK = 4000, 21


def mix(base: np.ndarray, partner: np.ndarray, w: slice, parts=bar.PARTS) -> tuple[np.ndarray, np.ndarray]:
    """Chandelier alone and the pair at its volatility, over [w]."""
    both = np.nan_to_num(base * parts[0] / bar.risk(base)) + np.nan_to_num(np.nan_to_num(partner) * parts[1] / bar.risk(partner))
    c, m = base[w], both[w]
    return c, m * c.std() / m.std()


def gain_range(c: np.ndarray, m: np.ndarray) -> list[float]:
    """95% range of the change in Sharpe, from blocks of days drawn for both together."""
    rng, n = np.random.default_rng(2412), len(c)
    start = rng.integers(n, size=(PATHS, n // BLOCK + 1))
    at = (start[:, :, None] + np.arange(BLOCK)).reshape(PATHS, -1)[:, :n] % n
    s = lambda x: x[at].mean(1) / x[at].std(1) * np.sqrt(bar.YEAR)  # noqa: E731
    return np.quantile(s(m) - s(c), [0.025, 0.975]).round(2).tolist()


def verdict(name: str) -> dict:
    net, double, w = whole(name), whole(name, 2.0), bar.window(END[name])
    a, p = bar.alone(net, END[name]), bar.pair(net, END[name])
    c, m = mix(bar.chandelier(), net, w)
    each = {}
    for label, period in bar.PERIODS.items():
        inside = bar.window(period)
        if np.count_nonzero(net[inside]) > 60 and np.isfinite(bar.risk(net)[inside]).mean() > 0.5:
            each[label] = round(bar.pair(net, period)["gain"], 2)
    slow = bar.pair(net, END[name], bar.chandelier(1.0))
    twice = bar.pair(double, END[name])
    record = net[bar.window(("2010-01-01", END[name][1]))]
    record = record[np.flatnonzero(record)[0]:]
    best = np.sort(net[w])[:-5]
    return {"alone": round(a["sharpe"], 2), "alone double": round(bar.sharpe(double[w]), 2), "return %": round(100 * a["return"], 1),
            "fall %": round(100 * a["fall"], 1), "solo": round(p["solo"], 2), "pair": round(p["pair"], 2), "gain": round(p["gain"], 2),
            "gain range": gain_range(c, m), "solo fall %": round(100 * p["solo fall"], 1), "pair fall %": round(100 * p["pair fall"], 1),
            "corr": round(p["corr"], 2), "gain by period": each, "better in": f"{sum(v > 0 for v in each.values())} of {len(each)}",
            "gain at double costs": round(twice["gain"], 2), "gain, chandelier at 1%": round(slow["gain"], 2),
            "alone without best 5 days": round(best.mean() / best.std() * np.sqrt(252), 2),
            "chance it is not luck": round(stats.chance_of_skill(record, TRIED[name]), 2),
            "passes": bool(a["sharpe"] >= 0.8 and bar.sharpe(double[w]) > 0 and p["gain"] >= 0.2 and p["pair fall"] >= p["solo fall"]
                           and sum(v > 0 for v in each.values()) > len(each) / 2)}


def monthly(weights: np.ndarray) -> np.ndarray:
    """D x K held at their value on the first day of each month."""
    month = bar.days().astype("datetime64[M]")
    first = np.maximum.accumulate(np.where(np.r_[True, month[1:] != month[:-1]], np.arange(len(weights)), 0))
    return weights[first]


def ways(r: np.ndarray) -> dict[str, np.ndarray]:
    """D x K returns to the return of each way of combining them; every weight is known the day before and set monthly."""
    d, k = r.shape
    unit = np.nan_to_num(0.10 / np.column_stack([bar.risk(x) for x in r.T]))  # rupees for 10% volatility each
    ready = (unit > 0).astype(float)
    in_risk = r * unit
    equal = ready / np.maximum(ready.sum(1, keepdims=True), 1)
    back = lambda x, n: np.stack([np.concatenate([[np.nan] * n, [x[t - n:t, j].mean() / max(x[t - n:t, j].std(), 1e-9)  # noqa: E731
                                                                for t in range(n, d)]]) for j in range(k)], 1)
    record = np.nan_to_num(np.maximum(back(in_risk, 504), 0)) * ready
    record = np.where(record.sum(1, keepdims=True) > 0, record / np.maximum(record.sum(1, keepdims=True), 1e-9), equal)
    least = equal.copy()
    for t in range(252, d):
        on = ready[t] > 0
        if t % 5 == 0 and on.sum() > 1:
            cov = np.cov(in_risk[t - 252:t, on].T) + 1e-8 * np.eye(on.sum())
            raw = np.maximum(np.linalg.solve(cov, np.ones(on.sum())), 0)
            least[t] = 0
            least[t, on] = raw / raw.sum()
        elif t % 5:
            least[t] = least[t - 1]
    out = {"equal risk": (in_risk * monthly(equal)).sum(1), "equal rupees": r.sum(1),
           "past Sharpe": (in_risk * monthly((equal + record) / 2)).sum(1), "least variance": (in_risk * monthly(least)).sum(1),
           "ridge": (in_risk * learnt(in_risk, ready, equal)).sum(1)}
    steady = out["equal risk"]
    now = np.sqrt(np.convolve(steady ** 2, np.ones(63) / 63)[:d] * 252)
    out["equal risk, steady volatility"] = steady * np.r_[0, np.minimum(0.10 / np.maximum(now, 1e-3), 3)[:-1]]
    return out


def learnt(x: np.ndarray, ready: np.ndarray, equal: np.ndarray) -> np.ndarray:
    """Weights from a ridge on each strategy's last 1, 3 and 12 months and the NIFTY's volatility, forecasting its next
    month; half the weight stays equal. Refitted each month on the months before."""
    from research.partner_models.nifty import market
    d, k = x.shape
    month = bar.days().astype("datetime64[M]")
    first = np.flatnonzero(np.r_[True, month[1:] != month[:-1]])
    first = first[first > 252]
    risk = market()["risk21"]
    rows, y = [], []
    for a, b in zip(first, [*first[1:], d]):
        for j in range(k):
            rows.append([x[a - n:a, j].mean() * 100 for n in (21, 63, 252)] + [risk[a - 1] * 100, 1.0])
            y.append(x[a:b, j].mean() * 100 if ready[a, j] else np.nan)
    rows, y = np.array(rows).reshape(len(first), k, -1), np.array(y).reshape(len(first), k)
    out = equal.copy()
    for m in range(36, len(first)):
        past, goal = rows[:m].reshape(-1, rows.shape[-1]), y[:m].ravel()
        good = np.isfinite(goal)
        fit = np.linalg.solve(past[good].T @ past[good] + 5 * np.eye(rows.shape[-1]), past[good].T @ goal[good])
        want = np.maximum(rows[m] @ fit, 0) * ready[first[m]]
        end = first[m + 1] if m + 1 < len(first) else d
        out[first[m]:end] = (equal[first[m]] + (want / want.sum() if want.sum() > 0 else equal[first[m]])) / 2
    return out


def whole(name: str, costs: float = 1.0) -> np.ndarray:
    """D: the lead's return after costs, 2026 included."""
    return np.nan_to_num(unseen.opening(name, costs) if name == OPEN else leads.series(name, costs)[0])


def table(names: list[str], period: tuple[str, str]) -> dict[str, dict]:
    c, w = bar.chandelier(), bar.window(period)
    r = np.column_stack([np.nan_to_num(c), *[whole(n) for n in names]])
    out = {"chandelier": {"sharpe": round(bar.sharpe(c[w]), 2), "fall %": round(100 * bar.fall(c[w]), 1), "range": None}}
    for name, x in ways(r).items():
        m = x[w] * c[w].std() / x[w].std()
        out[name] = {"sharpe": round(bar.sharpe(m), 2), "fall %": round(100 * bar.fall(m), 1), "range": gain_range(c[w], m)}
    return out


def main() -> None:
    found = {"picks": {n: verdict(n) for n in (OPEN, GOLD)}}
    net, _ = stocks.series("4 unfitted")
    found["stocks 4"] = {k: round(v, 2) for k, v in bar.pair(net, bar.SECOND).items()}
    o, g = whole(OPEN), whole(GOLD)
    w = bar.window(END[OPEN])
    found["corr of the two"] = round(float(np.corrcoef(o[w], g[w])[0, 1]), 2)
    found["all three"] = table([OPEN, GOLD], END[OPEN])
    found["all three to 2026"] = table([OPEN, GOLD], bar.SECOND)
    found["with momentum and gold"] = table([GOLD], bar.SECOND)
    found["with momentum and gold, 2012-20"] = table([GOLD], ("2012-01-01", "2020-12-31"))
    whole_pair = bar.pair(whole(OPEN), bar.SECOND)
    found["opening range to 2026"] = {k: round(v, 3) for k, v in (bar.alone(whole(OPEN), bar.SECOND) | whole_pair).items()}
    (WORK / "combine.json").write_text(json.dumps(found, indent=1))
    print(json.dumps(found, indent=1))


if __name__ == "__main__":
    main()
