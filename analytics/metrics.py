"""Statistical helpers and account-level performance analysis."""

from dataclasses import dataclass
from math import exp, fsum, isfinite, log1p, prod, sqrt
from statistics import NormalDist

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view

from .ledger import is_zero, replay

NORMAL = NormalDist()
NAN = float("nan")


def moments(xs):
    """(mean, sample stdev, skewness, non-excess kurtosis)."""
    n = len(xs)
    if n < 2:
        return (sum(xs) / n if n else 0.0), 0.0, 0.0, 3.0
    mean = sum(xs) / n
    dev = [x - mean for x in xs]
    m2 = sum(d * d for d in dev) / n
    m3 = sum(d**3 for d in dev) / n
    m4 = sum(d**4 for d in dev) / n
    sd = sqrt(sum(d * d for d in dev) / (n - 1))
    skew = m3 / m2**1.5 if m2 else 0.0
    kurt = m4 / m2**2 if m2 else 3.0
    return mean, sd, skew, kurt


def quantile(xs, q):
    """Linear-interpolation quantile of a sorted-able sample."""
    ys = sorted(xs)
    if not ys:
        return NAN
    pos = q * (len(ys) - 1)
    lo, hi = int(pos), min(int(pos) + 1, len(ys) - 1)
    return ys[lo] + (ys[hi] - ys[lo]) * (pos - lo)


def downside_deviation(rs, target=0.0):
    """Target downside deviation (Sortino): sqrt(mean of min(r - T, 0)^2)."""
    return sqrt(sum(min(r - target, 0.0) ** 2 for r in rs) / len(rs))


def cvar(rs, q):
    """Historical expected shortfall: mean of returns at or below quantile q."""
    cut = quantile(rs, q)
    tail = [r for r in rs if r <= cut]
    return sum(tail) / len(tail) if tail else cut


def sharpe_var(n, sr, g3, g4):
    """Variance of the estimated Sharpe ratio, Merton's result as used by
    Bailey & Lopez de Prado (2012): (1 - g3*SR + (g4-1)/4*SR^2) / (T-1)."""
    return (1 - g3 * sr + (g4 - 1) / 4 * sr**2) / (n - 1)


def probabilistic_sharpe(n, sr, g3, g4, sr_star=0.0):
    """Probabilistic Sharpe ratio: P(true SR > SR*), non-normality corrected."""
    var = 1 - g3 * sr + (g4 - 1) / 4 * sr**2
    return NORMAL.cdf((sr - sr_star) * sqrt(n - 1) / sqrt(var))


def min_track_record(sr, sr_star, g3, g4, alpha=0.05):
    """MinTRL: periods needed for SR to beat SR* with 1 - alpha confidence."""
    if sr <= sr_star:
        return float("inf")
    var = 1 - g3 * sr + (g4 - 1) / 4 * sr**2
    return 1 + var * (NORMAL.inv_cdf(1 - alpha) / (sr - sr_star)) ** 2


def expected_max_sharpe(trials, var_sharpe):
    """E[max SR] over `trials` independent trials with the same variance."""
    if trials < 2:
        return 0.0
    euler = 0.5772156649
    g = (1 - euler) * NORMAL.inv_cdf(1 - 1 / trials)
    g += euler * NORMAL.inv_cdf(1 - 1 / (trials * exp(1)))
    return sqrt(var_sharpe) * g


def cagr_of(final, initial, years):
    """Compound annual growth; a balance at or below zero is a total loss."""
    return (final / initial) ** (1 / years) - 1 if final > 0 else -1.0


def trade_returns(trades, equity, initial):
    """Each closed trade's P&L as a fraction of the equity before it was entered."""
    before = [initial, *equity]
    return [trade.pnl / before[trade.entry_i] for trade in trades]


def geometric_growth(returns):
    """Compounded mean return per period (Vince's geometric mean HPR - 1);
    a loss of everything in any period is a total loss."""
    if not returns:
        return 0.0
    if min(returns) <= -1:
        return -1.0
    return exp(fsum(log1p(r) for r in returns) / len(returns)) - 1


def ulcer_index(dd_pct):
    """Martin (1987): RMS of the percentage drawdown series."""
    return sqrt(sum(d * d for d in dd_pct) / len(dd_pct))


def drawdowns(equity, initial=None):
    """Return (dd_abs, peak_abs, episodes) for a list of equity values."""
    run_peak = float("-inf") if initial is None else initial
    dd, peaks = [], []
    for v in equity:
        run_peak = max(run_peak, v)
        peaks.append(run_peak)
        dd.append(v - run_peak)

    episodes, cur = [], None
    for i, (v, p) in enumerate(zip(equity, peaks)):
        at_peak = abs(v - p) < 1e-9
        if at_peak:
            if cur is not None:
                cur["recover"] = i
                episodes.append(cur)
                cur = None
        else:
            if cur is None:
                cur = {"peak_i": max(i - 1, 0), "trough_i": i, "recover": None}
            if dd[i] < dd[cur["trough_i"]]:
                cur["trough_i"] = i
    if cur is not None:
        episodes.append(cur)
    for ep in episodes:
        ep["depth"] = dd[ep["trough_i"]]
    return dd, peaks, episodes


@dataclass(slots=True)
class Performance:
    metrics: dict
    dates: list
    equity: list[float]
    peaks: list[float]
    drawdown: list[float]
    drawdown_pct: list[float]
    benchmark_equity: list[float]
    days: list
    day_equity: list[float]
    returns: list[float]


def daily_returns(equity, initial):
    """Returns between consecutive values; the first is measured from `initial`."""
    return [now / before - 1 for before, now in zip([initial, *equity], equity)]


def _drawdown_metrics(dd, peaks, dd_pct, episodes, dates, days):
    """Worst, longest and current drawdowns, and the five deepest episodes."""

    def depth_pct(episode):
        return episode["depth"] / peaks[episode["trough_i"]]

    def ep_days(episode):
        recovered = episode["recover"] is not None
        end = dates[episode["recover"]].date() if recovered else days[-1]
        return (end - dates[episode["peak_i"]].date()).days

    def ep_bars(episode):
        recovered = episode["recover"] is not None
        end = episode["recover"] if recovered else len(dates) - 1
        return sum(1 for i in range(episode["peak_i"], end + 1) if dd[i] < 0)

    worst_p = min(range(len(dd_pct)), key=dd_pct.__getitem__)
    worst_ep = min(episodes, key=depth_pct, default=None)
    longest_ep = max(episodes, key=ep_days, default=None)
    current_ep = episodes[-1] if episodes and episodes[-1]["recover"] is None else None
    top5 = sorted(episodes, key=depth_pct)[:5]
    underwater_days = sum(ep_days(episode) for episode in episodes)
    span_days = (days[-1] - days[0]).days
    recovered_at = worst_ep["recover"] if worst_ep is not None else None

    if recovered_at is not None:
        recovery = f"{dates[recovered_at]:%d %b %Y}"
    else:
        recovery = "not yet (open)" if worst_ep else "n/a"
    return dict(
        maxdd=dd[worst_p],
        maxdd_pct=dd_pct[worst_p] / 100,
        maxdd_peak=dates[worst_ep["peak_i"]] if worst_ep else dates[0],
        maxdd_trough=dates[worst_p],
        maxdd_len_days=(dates[worst_p] - dates[worst_ep["peak_i"]]).days if worst_ep else 0,
        maxdd_rec=recovery,
        cur_dd=dd[-1] / peaks[-1],
        cur_days=(days[-1] - dates[current_ep["peak_i"]].date()).days if current_ep else 0,
        avg_dd=sum(e["depth"] for e in episodes) / len(episodes) if episodes else 0.0,
        avg_dd_pct=sum(depth_pct(e) * 100 for e in episodes) / len(episodes) if episodes else 0.0,
        n_ep=len(episodes),
        longest_days=ep_days(longest_ep) if longest_ep else 0,
        longest_fills=ep_bars(longest_ep) if longest_ep else 0,
        underwater_pct=underwater_days / span_days if span_days else 0.0,
        underwater_days=underwater_days,
        span_days=span_days,
        top5=[episode["depth"] for episode in top5],
        peak_at_episode=[peaks[episode["trough_i"]] for episode in top5],
    )


def _trade_metrics(trades):
    """(per-trade statistics, gross win, gross loss, best trade, worst trade)."""
    pnls = [trade.pnl for trade in trades]
    wins = [pnl for pnl in pnls if pnl > 0]
    losses = [pnl for pnl in pnls if pnl <= 0]
    gross_win, gross_loss = sum(wins), -sum(losses)

    def longest_streak(is_hit):
        best = current = 0
        for pnl in pnls:
            current = current + 1 if is_hit(pnl) else 0
            best = max(best, current)
        return best

    best = max((t for t in trades if t.pnl > 0), key=lambda t: t.pnl, default=None)
    worst = min((t for t in trades if t.pnl <= 0), key=lambda t: t.pnl, default=None)
    stats = {
        "n": len(trades),
        "wins": len(wins),
        "losses": len(losses),
        "win_rate": len(wins) / len(trades) if trades else 0.0,
        "avg_win": gross_win / len(wins) if wins else 0.0,
        "avg_loss": -gross_loss / len(losses) if losses else 0.0,
        "payoff": (gross_win / len(wins)) / (gross_loss / len(losses))
        if wins and losses and gross_loss
        else 0.0,
        "expectancy": sum(pnls) / len(pnls) if pnls else 0.0,
        "max_win": best.pnl if best else None,
        "max_loss": worst.pnl if worst else None,
        "max_win_streak": longest_streak(lambda pnl: pnl > 0),
        "max_loss_streak": longest_streak(lambda pnl: pnl <= 0),
        "avg_hold_days": sum((t.exit - t.entry).total_seconds() / 86400 for t in trades)
        / len(trades)
        if trades
        else 0.0,
        "avg_hold_bars": sum(t.bars for t in trades) / len(trades) if trades else 0.0,
    }
    return stats, gross_win, gross_loss, best, worst


def _compounded_returns(days, day_equity, initial):
    """Month-by-month returns, and the calendar-year returns they compound to."""
    month_end = {}
    for day, value in zip(days, day_equity):
        month_end[(day.year, day.month)] = value
    monthly, by_year = {}, {}
    previous = initial
    for key in sorted(month_end):
        monthly[key] = month_end[key] / previous - 1
        by_year.setdefault(key[0], []).append(monthly[key])
        previous = month_end[key]
    annual = {year: prod(1 + r for r in returns) - 1 for year, returns in by_year.items()}
    return monthly, annual


def _points_by_period(trades):
    """Trade points summed by exit month and by exit year."""
    monthly, annual = {}, {}
    for trade in trades:
        key = (trade.exit.year, trade.exit.month)
        monthly[key] = monthly.get(key, 0.0) + trade.points
    for (year, _), value in monthly.items():
        annual[year] = annual.get(year, 0.0) + value
    return monthly, annual


def _benchmark_metrics(bh_equity, rets, initial, years, ppy, rf_r):
    """Buy-and-hold statistics, and the strategy's standing against them."""
    bh_dd, bh_peaks, _ = drawdowns(bh_equity, initial)
    bh_rets = daily_returns(bh_equity, initial)
    mean_r, sd_r, _, _ = moments(rets)
    b_mean, b_sd, _, _ = moments(bh_rets)
    bench = {
        "total": bh_equity[-1] / initial - 1,
        "final": bh_equity[-1],
        "cagr": cagr_of(bh_equity[-1], initial, years),
        "maxdd": min(d / p for d, p in zip(bh_dd, bh_peaks)),
        "sharpe": (b_mean - rf_r) / b_sd * sqrt(ppy) if b_sd else NAN,
        **dict.fromkeys(("ir", "te", "beta", "corr", "alpha", "up_cap", "down_cap"), NAN),
    }
    if not sd_r:
        return bench

    def capture(pairs):
        """Strategy return per unit of benchmark return, over the given days."""
        if not pairs or not sum(b for _, b in pairs):
            return NAN
        return (sum(a for a, _ in pairs) / len(pairs)) / (sum(b for _, b in pairs) / len(pairs))

    n = len(rets)
    active = [a - b for a, b in zip(rets, bh_rets)]
    a_mean, a_sd, _, _ = moments(active)
    cov = sum((a - mean_r) * (b - b_mean) for a, b in zip(rets, bh_rets)) / (n - 1)
    var_b = sum((b - b_mean) ** 2 for b in bh_rets) / (n - 1)
    beta = cov / var_b if var_b else NAN
    pairs = list(zip(rets, bh_rets))
    bench.update(
        ir=a_mean / a_sd * sqrt(ppy) if a_sd else NAN,
        te=a_sd * sqrt(ppy),
        beta=beta,
        corr=cov / (sd_r * b_sd) if b_sd else NAN,
        alpha=(mean_r - rf_r - beta * (b_mean - rf_r)) * ppy if isfinite(beta) else NAN,
        up_cap=capture([p for p in pairs if p[1] > 0]),
        down_cap=capture([p for p in pairs if p[1] < 0]),
    )
    return bench


def analyze(
    bars,
    *,
    initial,
    strategy,
    data,
    cost_model,
    rf=0.0,
    mar=0.0,
    trials=0,
    initial_source="cost configuration",
    benchmark_equity=None,
    account=None,
):
    if not bars:
        raise ValueError("at least two sessions are required for an annualized report")
    if not isfinite(initial) or initial <= 0:
        raise ValueError("initial equity must be positive")
    if benchmark_equity is not None and len(benchmark_equity) != len(bars):
        raise ValueError("benchmark equity must align with strategy bars")

    account = account or replay(bars, initial)
    equity = account.equity
    trades = account.trades
    dates = [bar.dt for bar in bars]
    n_bars = len(bars)
    day_index = {dt.date(): i for i, dt in enumerate(dates)}  # last bar of each day
    days = sorted(day_index)
    day_equity = [equity[day_index[day]] for day in days]
    n_days = len(days)
    if n_days < 2:
        raise ValueError("at least two sessions are required for an annualized report")
    for dt, value in zip(dates, equity):
        if not isfinite(value) or value <= 0:
            raise ValueError(
                f"account equity became non-positive on {dt:%Y-%m-%d %H:%M}; "
                "return-based statistics are undefined"
            )

    rets = daily_returns(day_equity, initial)
    years = (days[-1] - days[0]).days / 365.25
    ppy = n_days / years
    mean_r, sd_r, skew, kurt = moments(rets)
    ann_ret = mean_r * ppy
    ann_vol = sd_r * sqrt(ppy)
    rf_r, mar_r = rf / ppy, mar / ppy
    total = equity[-1] / initial - 1
    cagr = cagr_of(equity[-1], initial, years)

    dd, peaks, episodes = drawdowns(equity, initial)
    dd_pct = [value / peak * 100 for value, peak in zip(dd, peaks)]
    drawdown = _drawdown_metrics(dd, peaks, dd_pct, episodes, dates, days)
    maxdd_pct = drawdown["maxdd_pct"]

    downside = downside_deviation(rets, mar_r)
    omega_num = sum(max(r - mar_r, 0.0) for r in rets)
    omega_den = sum(max(mar_r - r, 0.0) for r in rets)
    ulcer = ulcer_index(dd_pct)
    sharpe = (mean_r - rf_r) / sd_r * sqrt(ppy) if sd_r else NAN
    sortino = (mean_r - mar_r) / downside * sqrt(ppy) if downside else NAN
    calmar = cagr / abs(maxdd_pct) if maxdd_pct else NAN

    trade_stats, gross_win, gross_loss, best_t, worst_t = _trade_metrics(trades)
    monthly, annual = _compounded_returns(days, day_equity, initial)
    monthly_points, annual_points = _points_by_period(trades)

    bench = None
    bench_bars = []
    if benchmark_equity is not None:
        bench_bars = list(benchmark_equity)
        bh_equity = [bench_bars[day_index[day]] for day in days]
        bench = _benchmark_metrics(bh_equity, rets, initial, years, ppy, rf_r)

    sr_period = (mean_r - rf_r) / sd_r if sd_r else NAN
    psr0 = probabilistic_sharpe(n_days, sr_period, skew, kurt) if sd_r else NAN
    sr_target = 1.0 / sqrt(ppy)
    if not sd_r:
        mintrl = NAN
    elif probabilistic_sharpe(n_days, sr_period, skew, kurt, sr_target) >= 0.95:
        mintrl = 0.0
    else:
        mintrl = min_track_record(sr_period, sr_target, skew, kurt)
    var_sharpe = sharpe_var(n_days, sr_period, skew, kurt) * ppy if sd_r else 0.0
    emax = expected_max_sharpe(trials, var_sharpe)
    dsr = (
        probabilistic_sharpe(n_days, sr_period, skew, kurt, sr_star=emax / sqrt(ppy))
        if sd_r and trials > 0
        else NAN
    )
    var95, var99 = quantile(rets, 0.05), quantile(rets, 0.01)

    values = dict(
        strategy=strategy,
        data=data,
        n_bars=n_bars,
        n_days=n_days,
        n_trades=len(trades),
        d0=days[0],
        d1=days[-1],
        years=years,
        initial=initial,
        final=equity[-1],
        pnl=equity[-1] - initial,
        total=total,
        final_realized=initial + account.realized_pnl[-1],
        final_unrealized=equity[-1] - initial - account.realized_pnl[-1],
        cagr=cagr,
        ann_ret=ann_ret,
        ann_vol=ann_vol,
        ppy=ppy,
        best_day_r=max(rets),
        best_day=days[rets.index(max(rets))],
        worst_day_r=min(rets),
        worst_day=days[rets.index(min(rets))],
        pos_days=sum(1 for r in rets if r > 0),
        monthly=monthly,
        rf=rf,
        mar=mar,
        sharpe=sharpe,
        sortino=sortino,
        calmar=calmar,
        omega=omega_num / omega_den if omega_den else NAN,
        ulcer=ulcer,
        upi=ann_ret * 100 / ulcer if ulcer else NAN,
        recovery=total / abs(maxdd_pct) if maxdd_pct else NAN,
        profit_factor=gross_win / gross_loss if gross_loss else NAN,
        trade_growth=geometric_growth(trade_returns(trades, equity, initial)),
        **drawdown,
        trades=trade_stats,
        max_win_date=best_t.exit if best_t else None,
        max_loss_date=worst_t.exit if worst_t else None,
        total_fees=account.fees,
        gross_win=gross_win,
        cost_model=cost_model,
        initial_source=initial_source,
        exposure=sum(1 for qty in account.net_qty if not is_zero(qty)) / n_bars,
        var95=var95,
        var99=var99,
        cvar95=cvar(rets, 0.05),
        cvar99=cvar(rets, 0.01),
        skew=skew,
        kurt=kurt,
        tail=abs(quantile(rets, 0.95)) / abs(var95) if var95 else NAN,
        pos_months=sum(1 for r in monthly.values() if r > 0),
        best_m=max(monthly.values()),
        worst_m=min(monthly.values()),
        psr=psr0,
        mintrl=mintrl,
        trials=trials,
        emax=emax,
        dsr=dsr,
        annual=annual,
        bench=bench,
        monthly_points=monthly_points,
        annual_points=annual_points,
    )
    return Performance(
        metrics=values,
        dates=dates,
        equity=equity,
        peaks=peaks,
        drawdown=dd,
        drawdown_pct=dd_pct,
        benchmark_equity=bench_bars,
        days=days,
        day_equity=day_equity,
        returns=rets,
    )


def benchmark_daily_returns(performance):
    """Align benchmark returns with the strategy's session-ending values."""
    if not performance.benchmark_equity:
        return []
    day_index = {dt.date(): index for index, dt in enumerate(performance.dates)}
    equity = [performance.benchmark_equity[day_index[day]] for day in performance.days]
    return daily_returns(equity, performance.metrics["initial"])


def rolling_analysis(performance, window=126):
    """Session-aligned rolling Sharpe, Sortino, volatility, and beta."""
    count = len(performance.days)
    result = {"sharpe": [None] * count, "sortino": [None] * count,
              "volatility": [None] * count, "beta": [None] * count}
    if count < window:
        return result
    ppy = performance.metrics["ppy"]
    rf = performance.metrics["rf"] / ppy
    mar = performance.metrics["mar"] / ppy
    samples = sliding_window_view(np.asarray(performance.returns, dtype=float), window)
    mean = samples.mean(axis=1)
    sd = samples.std(axis=1, ddof=1)
    downside = np.sqrt((np.minimum(samples - mar, 0.0) ** 2).mean(axis=1))

    def ratio(numerator, denominator):
        """numerator / denominator, None where the denominator is zero."""
        return [n / d if d else None for n, d in zip(numerator.tolist(), denominator.tolist())]

    tail = slice(window - 1, count)
    result["sharpe"][tail] = ratio((mean - rf) * sqrt(ppy), sd)
    result["sortino"][tail] = ratio((mean - mar) * sqrt(ppy), downside)
    result["volatility"][tail] = (sd * sqrt(ppy)).tolist()
    benchmark = benchmark_daily_returns(performance)
    if benchmark:
        bench = sliding_window_view(np.asarray(benchmark, dtype=float), window)
        bench_centered = bench - bench.mean(axis=1, keepdims=True)
        covariance = ((samples - mean[:, None]) * bench_centered).sum(axis=1) / (window - 1)
        result["beta"][tail] = ratio(covariance, (bench_centered ** 2).sum(axis=1) / (window - 1))
    return result


def worst_drawdowns(performance, limit=10):
    """Return the deepest drawdown episodes, deepest first."""
    dd, peaks, episodes = drawdowns(
        performance.equity, performance.metrics["initial"]
    )
    ordered = sorted(
        episodes,
        key=lambda episode: episode["depth"] / peaks[episode["trough_i"]],
    )[:limit]
    rows = []
    for episode in ordered:
        peak_i = episode["peak_i"]
        recover = episode["recover"]
        end_i = recover if recover is not None else len(performance.dates) - 1
        rows.append({
            "start": performance.dates[peak_i].strftime("%Y-%m-%d"),
            "trough": performance.dates[episode["trough_i"]].strftime("%Y-%m-%d"),
            "recovered": performance.dates[recover].strftime("%Y-%m-%d")
            if recover is not None else "Open",
            "depth": episode["depth"] / peaks[episode["trough_i"]],
            "days": (performance.dates[end_i].date() - performance.dates[peak_i].date()).days,
        })
    return rows


def yearly_comparison(performance):
    """Compounded yearly strategy returns with an optional benchmark comparison."""
    strategy = performance.metrics["annual"]
    benchmark = benchmark_daily_returns(performance)
    benchmark_annual = {}
    if benchmark:
        for day, value in zip(performance.days, benchmark):
            benchmark_annual.setdefault(day.year, []).append(value)
        benchmark_annual = {
            year: prod(1 + value for value in values) - 1
            for year, values in benchmark_annual.items()
        }
    year_end = {}
    for day, equity in zip(performance.days, performance.day_equity):
        year_end[day.year] = equity
    rows = []
    previous = performance.metrics["initial"]
    for year, strategy_return in sorted(strategy.items()):
        profit = year_end[year] - previous
        previous = year_end[year]
        benchmark_return = benchmark_annual.get(year)
        rows.append({
            "year": year,
            "strategy": strategy_return,
            "profit": profit,
            "benchmark": benchmark_return,
            "multiplier": (1 + strategy_return) / (1 + benchmark_return)
            if benchmark_return is not None and benchmark_return != -1 else None,
            "won": strategy_return > benchmark_return
            if benchmark_return is not None else None,
        })
    return rows


def return_histogram(returns, bins=30):
    """Histogram counts with a same-scale normal-density overlay."""
    if not returns:
        return []
    lower, upper = min(returns), max(returns)
    if lower == upper:
        return [{"x": lower, "count": len(returns), "density": len(returns)}]
    width = (upper - lower) / bins
    counts = [0] * bins
    for value in returns:
        index = min(int((value - lower) / width), bins - 1)
        counts[index] += 1
    mean, sd, _, _ = moments(returns)
    normal = NormalDist(mean, sd) if sd else None
    output = []
    for index, count in enumerate(counts):
        center = lower + (index + 0.5) * width
        density = normal.pdf(center) * len(returns) * width if normal else 0.0
        output.append({"x": center, "count": count, "density": density})
    return output


def distribution_analysis(performance):
    """Daily distribution plus the monthly-return histogram."""
    return {
        "daily": return_histogram(performance.returns),
        "monthly": return_histogram(list(performance.metrics["monthly"].values())),
    }
