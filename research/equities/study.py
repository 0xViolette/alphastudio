"""Run the study in the order of its plan (.scratch/equity-factors/PLAN.md).

    uv run python -m research.equities.study all         # about five minutes
    uv run python -m research.equities.study choices Momentum   # one step for some names

Results go to reports/equities/results/<last day seen>. Nothing after December 2020 is seen, unless --open opens the
sealed years."""

from __future__ import annotations

import argparse
import json
import os
from dataclasses import replace
from functools import partial
from multiprocessing import Pool

import numpy as np

from research.equities import after, benchmarks, checks, evaluation, factors, robustness, stats
from research.equities.evaluation import (FAMILIES, SINGLES, evaluate, hedged, needs_accounts, scored,
                                           setting, universe)
from research.equities.trading import Costs, Rules, simulate
from workspace import ROOT

WORKERS = 3
COMBINATIONS = ["Momentum + Quality", "Momentum + Quality + Value", "Momentum + Quality + Value + Earnings",
                "Momentum + Quality + Value + Earnings, by record", "Momentum + Reversal", "Momentum + low volatility"]
PARTS = ["100 most traded", "the next 100", "the last 100", "calmer half", "wilder half"]
CASES = {"NIFTY futures": "futures", "options, 0.5% slippage": "synthetic"}


def results():
    return ROOT / "reports" / "equities" / "results" / evaluation.until()


def save(name: str, table: dict, **series: np.ndarray) -> None:
    results().mkdir(parents=True, exist_ok=True)
    (results() / f"{name}.json").write_text(json.dumps(table, indent=1))
    if series:
        np.savez_compressed(results() / f"{name}.npz", **{k: np.asarray(v, np.float32) for k, v in series.items()})


def shown(label: str, table: dict[str, dict], spreads: dict[str, dict] | None = None) -> None:
    """One line: the periods that decide, which are the accounts' own where there is no other."""
    periods = [p for p in ("design", "check", "sealed") if p in table]
    print(f"{label:35s}" + " | ".join(
        f"{p}:" + (f" spread {spreads[p]['spread']:5.1%} t {spreads[p]['spread_t']:4.1f}" if spreads else "")
        + f" net {x['cagr']:5.1%} Sharpe {x['sharpe']:5.2f} fall {x['drawdown']:4.0%} ahead {x['against_universe']['ahead']:5.1%} cost {x['cost']:5.1%}"
        for p in (periods if "design" in table else ["accounts", *periods]) for x in [table[p]]), flush=True)


def wanted(name: str) -> list[str] | None:
    """The periods in which [name] can be tested; all when None."""
    return evaluation.WITH_ACCOUNTS if needs_accounts(name) else None


def step_checks() -> None:
    universe()
    with Pool(WORKERS) as pool:
        table = dict(pool.imap(checks.one, checks.CHECKS))
    save("checks", table)
    for name, found in table.items():
        print(f"{name:24s}" + "  ".join(f"{k} {v:.3f}" for k, v in found.items()))


# --- one signal, family or combination -------------------------------------------------------------------------------

def one_portfolio(name: str) -> tuple[str, dict, dict]:
    member, score, rules = scored(name)
    compared, periods = universe(needs_accounts(name)), wanted(name)
    fifth = factors.fifths(setting().facts, member, score, rules.every, rules.starts)
    result = simulate(setting().facts, member, score, rules)
    table = {"needs_accounts": needs_accounts(name), "spread": evaluation.spread(fifth, periods),
             "portfolio": evaluate(result, compared, periods)}
    return name, table, {"fifths": fifth, "decay": factors.decay(setting().facts, member, score),
                         "net": result.net.mean(0), "gross": result.gross.mean(0), "hedged": hedged(result).mean(0)}


def step_portfolios(*names: str) -> None:
    """Does it sort shares, and does its portfolio pay?"""
    s = setting()
    for with_accounts in {False, any(map(needs_accounts, names))}:  # made before the workers start, who share the files
        whole = universe(with_accounts)
        save("universe with accounts" if with_accounts else "universe",
             evaluate(whole, universe(), evaluation.WITH_ACCOUNTS if with_accounts else None), net=whole.net.mean(0))
    save("market", {}, nifty=s.nifty, market=s.market, cash=s.cash, days=s.days.astype("datetime64[D]").astype(np.int64))
    with Pool(WORKERS) as pool:
        for name, table, series in pool.imap(one_portfolio, names):
            save(f"portfolio {name}", table, **series)
            shown(name, table["portfolio"], table["spread"])


def step_singles(*families: str) -> None:
    """Every signal of the [families] alone."""
    step_portfolios(*(name for name, (family, _) in SINGLES.items() if family in families))


# --- how the portfolio is built --------------------------------------------------------------------------------------

def choices(base: Rules) -> dict[str, tuple[Rules, Costs, int]]:
    """The base case and every single change to it: rules, costs and size of the universe."""
    usual, out = Costs(), {"base": (base, Costs(), 300)}
    for hold in (10, 20, 40):
        out[f"{hold} shares"] = replace(base, hold=hold, keep=2 * hold), usual, 300
    for sessions in (2, 3, 5, 10, 21, 42, 63, 126, 252):
        if sessions != base.every:
            out[f"every {sessions} sessions"] = replace(base, every=sessions, starts=min(sessions, 4)), usual, 300
    out |= {"sold below rank 30": (replace(base, keep=30), usual, 300), "sold below rank 90": (replace(base, keep=90), usual, 300),
            "calm shares weigh more": (replace(base, calm_more=True), usual, 300),
            "at most 25% a sector": (replace(base, sector_cap=0.25), usual, 300),
            "calm more, 5% a share, 25% a sector": (replace(base, calm_more=True, share_cap=0.05, sector_cap=0.25), usual, 300),
            "no beta above 1": (replace(base, beta_cap=1.0), usual, 300),
            "200 most traded": (base, usual, 200), "500 most traded": (base, usual, 500)}
    return out | {label: (rules, costs, 300) for label, (rules, costs) in stresses(base).items()}


def stresses(base: Rules) -> dict[str, tuple[Rules, Costs]]:
    """Changes to the circumstances, which nobody can choose."""
    return {"Rs 25 lakh": (base, Costs(capital=25e5)), "Rs 50 crore": (base, Costs(capital=50e7)),
            "costs doubled": (base, Costs(times=2)), "one day later": (replace(base, delay=2), Costs()),
            "a week later": (replace(base, delay=6), Costs())}


def one_choice(name: str, label: str) -> tuple[str, dict, np.ndarray]:
    rules, costs, size = choices(scored(name)[2])[label]
    member, score, _ = scored(name, size)
    result = simulate(setting().facts, member, score, rules, costs)
    return label, evaluate(result, universe(needs_accounts(name)), wanted(name)), result.net.mean(0)


def step_choices(*names: str) -> None:
    """The base portfolio with one thing changed at a time, then the changes picked as one would have at the time."""
    for name in names:
        base = scored(name)[2]
        universe(needs_accounts(name))
        table, series = {}, {}
        with Pool(WORKERS) as pool:
            for label, found, net in pool.imap(partial(one_choice, name), choices(base)):
                table[label], series[label] = found, net
                shown(label, found)
        picked, net = walked_forward({k: v for k, v in series.items() if k not in stresses(base)},
                                     2018 if needs_accounts(name) else 2011)
        save(f"choices {name}", table | {"picked each January": picked}, **series, **{"picked each January": net})


def walked_forward(nets: dict[str, np.ndarray], first: int) -> tuple[dict, np.ndarray]:
    """Each January from [first], the choice with the best Sharpe so far is used for the year."""
    s = setting()
    year, out, picks = s.days.astype("datetime64[Y]").astype(int) + 1970, nets["base"].copy(), {}
    begin = int(np.flatnonzero(out)[0])
    for y in range(first, int(year[-1]) + 1):
        past, now = slice(begin, int(np.searchsorted(year, y))), year == y
        picks[y] = max(nets, key=lambda label: stats.sharpe(nets[label][past] - s.cash[past]))
        out[now] = nets[picks[y]][now]
    used = year >= first
    sides = {label: stats.performance(x[used], s.cash[used], s.days[used]) for label, x in
             {"picked": out, "base": nets["base"], "best afterwards": max(
                 nets.values(), key=lambda x: stats.sharpe(x[used] - s.cash[used]))}.items()}
    print(f"picked each January since {first}: " + ", ".join(f"{k} {v['cagr']:.1%} Sharpe {v['sharpe']:.2f}" for k, v in sides.items()))
    return {"from": first, "picks": picks} | sides, out


# --- where the effect lives ---------------------------------------------------------------------------------------------

def parted(member: np.ndarray) -> dict[str, np.ndarray]:
    """The members split by what else could explain a return: how much they trade, and how much they move."""
    known = setting().facts
    middle = np.nanmedian(np.where(member, known.volatility, np.nan), axis=1, keepdims=True)
    return {"100 most traded": member & (known.rank <= 100), "the next 100": member & (known.rank > 100) & (known.rank <= 200),
            "the last 100": member & (known.rank > 200), "calmer half": member & (known.volatility <= middle),
            "wilder half": member & (known.volatility > middle)}


def one_part(name: str, part: str) -> tuple[str, str, dict]:
    member, score, rules = scored(name)
    own = parted(member)[part]
    return name, part, evaluation.spread(factors.fifths(setting().facts, own, score, rules.every, rules.starts), wanted(name))


def step_parts(*names: str) -> None:
    """Best fifth less worst among only the most or least traded members, and only the calm or wild ones."""
    universe(any(map(needs_accounts, names)))
    table = {name: {} for name in names}
    with Pool(WORKERS) as pool:
        for name, part, found in pool.starmap(one_part, [(n, p) for n in names for p in PARTS]):
            table[name][part] = found
            print(f"{name:20s}{part:18s}" + " | ".join(f"{k} {x['spread']:6.1%} t {x['spread_t']:4.1f}" for k, x in found.items()))
    save("parts", table)


# --- whether it is real, and what it adds ------------------------------------------------------------------------------

def tried() -> int:
    """How many portfolios were tried so far: signals, families, combinations, and changes to them."""
    tables = [json.loads(path.read_text()) for path in results().glob("*.json")]
    return sum("portfolio" in t for t in tables) + sum(len(t) - 2 for t in tables if "base" in t)  # less base and picked


def step_robustness(*names: str) -> None:
    s = setting()
    for name in names:
        table, series = robustness.examined(name)
        ahead = simulate(s.facts, *scored(name)).net.mean(0) - universe(needs_accounts(name)).net.mean(0)
        table["tried"], table["skill"] = tried(), {p: stats.chance_of_skill(ahead[s.window(p)], tried()) for p in table["random"]}
        save(f"robustness {name}", table, **series)
        print(name, json.dumps({k: table[k] for k in ("random", "tried", "skill")}))


def step_mix(*names: str) -> None:
    """The portfolio beside chandelier, the trend strategy that already runs. Its money is in margin and earns cash's
    return as well, so both sides are measured above cash."""
    s, table, series = setting(), {}, {}
    trend = {case: benchmarks.chandelier(s.days, kind) for case, kind in CASES.items()}
    for name in names:
        saved = np.load(results() / f"portfolio {name}.npz")
        for side in ("net", "hedged"):
            for case, other in trend.items():
                on = np.isfinite(other) & (s.days >= np.datetime64("2010-01-01")) & (saved["net"] != 0)
                if on.sum() < stats.YEAR:
                    continue
                shares, own = saved[side][on] - s.cash[on], other[on]
                months = [stats.periods(x, s.days[on], "M")[1] for x in (shares, own)]
                table[f"{name}, {side}, {case}"] = {
                    "from": str(s.days[on][0]), "correlation": float(np.corrcoef(*months)[0, 1]),
                    "in falls": float(shares[own < np.quantile(own, 0.1)].mean() * 1e4),
                    "mixes": {f"{w:.0%}": stats.performance(w * shares + (1 - w) * own + s.cash[on], s.cash[on], s.days[on])
                              for w in np.arange(0, 1.01, 0.1)}}
                best = {w: round(m["sharpe"], 2) for w, m in table[f"{name}, {side}, {case}"]["mixes"].items()}
                print(name, side, case, table[f"{name}, {side}, {case}"]["from"],
                      f"correlation {table[f'{name}, {side}, {case}']['correlation']:.2f} Sharpe by share of money:", best)
    save("mix", table, **{f"chandelier {case}": np.nan_to_num(x) for case, x in trend.items()}, **series)


def step_after() -> None:
    """My portfolios beside NSE's factor indices, the way from its momentum index to mine, and momentum with prices
    from a second source. Needs --open."""
    net = {name: np.load(results() / f"portfolio {name}.npz")["net"].astype(float) for name in after.INDICES}
    table = {"to": str(setting().days[after.window().stop - 1]), "indices": after.index_and_mine(net), "steps": after.steps(),
             "second source": after.second_source()}
    save("after", table)
    for name, x in table["indices"].items():
        print(f"{name:16s}mine {x['mine']['cagr']:6.1%} Sharpe {x['mine']['sharpe']:5.2f} | NSE's {x['index']['cagr']:6.1%} Sharpe {x['index']['sharpe']:5.2f}")
    for name, x in table["steps"].items():
        print(f"{name:90s}{x['cagr']:6.1%} Sharpe {x['sharpe']:5.2f}")
    agreement, *sources = table["second source"].items()
    print(*agreement)
    for name, x in sources:
        print(f"{name:20s}momentum {x['momentum']['cagr']:6.1%} all shares {x['all shares']['cagr']:6.1%}")


def step_all() -> None:
    families = [*FAMILIES, "Control"]
    step_checks()
    step_singles(*families)
    step_portfolios(*FAMILIES, *COMBINATIONS)
    step_parts(*FAMILIES)
    step_choices("Momentum", "Reversal")
    step_robustness("Momentum")
    step_mix("Momentum", "Quality", "Momentum + Quality", "Momentum + low volatility", "low volatility")
    if np.datetime64(evaluation.until()) > np.datetime64(after.FROM):
        step_after()


STEPS = {"all": step_all, "checks": step_checks, "singles": step_singles, "portfolios": step_portfolios, "parts": step_parts,
         "choices": step_choices, "robustness": step_robustness, "mix": step_mix, "after": step_after}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("step", choices=STEPS)
    parser.add_argument("names", nargs="*", help=f"families ({', '.join(FAMILIES)}, Control), signals, or 'A + B'")
    parser.add_argument("--open", action="store_true", help="see the sealed years, 2021 to 2026")
    given = parser.parse_args()
    if given.open:
        os.environ[evaluation.SWITCH] = evaluation.PERIODS["sealed"][1]
    STEPS[given.step](*given.names)


if __name__ == "__main__":
    main()
