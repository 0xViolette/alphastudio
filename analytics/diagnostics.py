"""Cross-check the OCaml indicators, and sizing made of them, against Python's own calculation of them.

They are read off `indicators`, a strategy for tests that never trades (rheoverse/rheo-live/test/fixtures/
fixtures.ml), with numbers of its own: changing a strategy that trades never breaks the check. It runs as a
strategy process, which steps the same graphs a backtest does."""

import math
import random

from live import protocol
from live.strategy import StrategyProcess
from market.bars import Bar
from workspace import ROOT

STRATEGIES = ROOT / "_build" / "default" / "rheoverse" / "rheo-live" / "test" / "fixtures" / "strategies.exe"

N_BARS = 300
SEED = 42
TOLERANCE = 1e-9  # relative

# the numbers of `indicators`: keep the two the same
ECH, ATRBARS, MA = 10, 20, 65
BPV, RISK, EQUITY, LEV, ATRG = 65.0, 0.01, 3_000_000.0, 2.0, 2.0


def random_bars(n=N_BARS, seed=SEED):
    """Geometric random walk with drift; high/low extend the body."""
    rng = random.Random(seed)
    bars = []
    c = 5000.0
    for i in range(n):
        o = c
        c = o * math.exp(rng.gauss(0.0003, 0.01))
        hi = max(o, c) * (1.0 + rng.random() * 0.004)
        lo = min(o, c) * (1.0 - rng.random() * 0.004)
        bars.append((i * 60_000, o, hi, lo, c))
    return bars


# ---- reference implementation (None == DSL's Pending) ----
#
# Semantics mirrored from rheoverse/rheo/lib and rheoverse/rheo-ta/lib:
#  - any binary/unary op with a Pending operand is Pending
#  - window n s = [s; pre s; ...] (n elems, newest first); sma/highest/
#    lowest fold over it, so they are Pending until n present values exist
#  - sum folds left starting at 0.0, newest element first (FP order kept
#    identical to OCaml's fold_left)
#  - ema n s: recurrence; while the knot (previous loop value) is Pending,
#    take sma n s verbatim, else alpha*s + (1-alpha)*prev, alpha = 2/(n+1)
#  - tr: Pending on the first bar (pre close is Pending there)


def sma_series(n, s):
    out = []
    for i in range(len(s)):
        if i - n + 1 < 0:
            out.append(None)
            continue
        acc = 0.0
        ok = True
        for k in range(n):
            x = s[i - k]
            if x is None:
                ok = False
                break
            acc += x
        out.append(acc / n if ok else None)
    return out


def ema_series(n, s):
    alpha = 2.0 / (n + 1)
    seed = sma_series(n, s)
    out = []
    prev = None
    for i in range(len(s)):
        if prev is None:
            cur = seed[i]
        elif s[i] is None:
            cur = None
        else:
            cur = s[i] * alpha + prev * (1.0 - alpha)
        out.append(cur)
        prev = cur
    return out


def rolling_extreme(n, s, fn):
    out = []
    for i in range(len(s)):
        if i - n + 1 < 0 or any(x is None for x in s[i - n + 1 : i + 1]):
            out.append(None)
        else:
            out.append(fn(s[i - n + 1 : i + 1]))
    return out


def fmap(f, s):
    return [None if x is None else f(x) for x in s]


def reference(bars, bpv=BPV, equity=EQUITY):
    highs = [b[2] for b in bars]
    lows = [b[3] for b in bars]
    closes = [b[4] for b in bars]
    tr = [None]
    for i in range(1, len(bars)):
        pc = closes[i - 1]
        tr.append(max(highs[i] - lows[i], abs(highs[i] - pc), abs(lows[i] - pc)))

    le = fmap(lambda x: x + 0.05, rolling_extreme(ECH, highs, max))
    se = fmap(lambda x: x - 0.05, rolling_extreme(ECH, lows, min))
    atr1 = sma_series(ATRBARS, tr)
    atr = ema_series(20, atr1)
    mov = ema_series(MA, closes)

    # the strategy never trades, so realised_pnl stays 0
    netequity = equity * LEV

    def div(a, b):
        return None if a is None or b is None else a / b

    qty1 = fmap(lambda a: (netequity * RISK) / ((ATRG * a) * bpv), atr)
    qty2 = fmap(lambda x: div(netequity, x * bpv), le)
    qty3 = fmap(lambda x: div(netequity, x * bpv), se)
    con1 = fmap(lambda q: float(math.floor(q)), qty1)
    con2 = fmap(lambda q: float(math.floor(q)), qty2)
    con3 = fmap(lambda q: float(math.floor(q)), qty3)
    tradecon = [
        None if any(x is None for x in (a, b, c)) else max(min(a, b, c), 1.0)
        for a, b, c in zip(con1, con2, con3)
    ]

    trail_mult, trail_n = 2.0, 22
    highest_high = rolling_extreme(trail_n, highs, max)
    chand_l = [
        None if hi is None or a is None else hi - trail_mult * a
        for hi, a in zip(highest_high, atr)
    ]
    lowest_low = rolling_extreme(trail_n, lows, min)
    chand_s = [
        None if lo is None or a is None else lo + trail_mult * a
        for lo, a in zip(lowest_low, atr)
    ]

    return {
        "atr1": atr1,
        "atr": atr,
        "mov": mov,
        "tradecon": tradecon,
        "le": le,
        "se": se,
        "chand_l": chand_l,
        "chand_s": chand_s,
    }


# ---- OCaml's values, and the comparison ----


def observed(bars):
    """Name -> a value per bar (None while pending), as the `indicators` strategy observes them."""
    if not STRATEGIES.exists():
        raise ValueError(f"missing {STRATEGIES}: run `dune build`")
    columns = {}
    with StrategyProcess([STRATEGIES, "indicators", "serve"]) as process:
        process.call(protocol.Hello(BPV, EQUITY))
        for bar in bars:
            (stepped,) = process.call(Bar(*bar))
            for name, value in stepped.record.observations:
                columns.setdefault(name, []).append(value)
    return columns


def problems(name, got, want):
    """Where OCaml's column [got] isn't Python's [want]: pending on other bars, or another value."""
    found = []
    for n, (a, b) in enumerate(zip(got, want, strict=True), 1):
        if (a is None) != (b is None) or (a is not None and not math.isclose(a, b, rel_tol=TOLERANCE)):
            found.append(f"{name} bar {n}: OCaml {a}, Python {b}")
    return found


def check_signals():
    """Every indicator's problems, by name: all empty when OCaml and Python agree."""
    bars = random_bars()
    got, want = observed(bars), reference(bars)
    if got.keys() != want.keys():
        raise ValueError(f"OCaml observes {sorted(got)}, Python works out {sorted(want)}")
    return {name: problems(name, got[name], want[name]) for name in want}
