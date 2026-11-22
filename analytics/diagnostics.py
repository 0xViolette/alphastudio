"""Cross-check chandelier probes against independent Python calculations."""

import math
import os
import random
import struct
import subprocess
import sys

import numpy as np

from . import columns

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = os.path.join(ROOT, "_build", "default", "research", "strategies", "chandelier.exe")

N_BARS = 300
SEED = 42

# strategy parameters (keep in sync with research/strategies/chandelier.ml)
ECH, ATRBARS, MA = 10, 20, 65
BPV, RISK, EQUITY, LEV, ATRG = 65.0, 0.01, 3_000_000.0, 2.0, 2.0

# fill-dependent probes: they read Position.entry_price / bars_since(entered)
FILL_DEPENDENT = ("atr_at_entry", "lx2n", "sx2n")


def gen_bars(n=N_BARS, seed=SEED):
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
# Semantics mirrored from rheo/lib and rheo-ta/lib:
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


def rolling_ext(n, s, fn):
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

    le = fmap(lambda x: x + 0.05, rolling_ext(ECH, highs, max))
    se = fmap(lambda x: x - 0.05, rolling_ext(ECH, lows, min))
    atr1 = sma_series(ATRBARS, tr)
    atr = ema_series(20, atr1)
    mov = ema_series(MA, closes)

    # realised_pnl stays 0 until the first fill, so every sizing column below is
    # exact while the book is flat (after that the ledger path is theirs)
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
        None if any(x is None for x in (a, b, c)) else max(min(a, b, c), 2.0)
        for a, b, c in zip(con1, con2, con3)
    ]

    trail_mult, trail_n = 2.0, 22
    highest_high = rolling_ext(trail_n, highs, max)
    chand_l = [
        None if hi is None or a is None else hi - trail_mult * a
        for hi, a in zip(highest_high, atr)
    ]
    lowest_low = rolling_ext(trail_n, lows, min)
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


# ---- run OCaml, parse CSV, compare ----


def run_ocaml(bars, cost_argv=None):
    """Returns (names, probes, ohlc, filled, stderr): probes is a dict of
    name -> [float] of the strategy's observations (missing = nan), ohlc the
    Open/High/Low/Close per bar, filled a per-bar flag."""
    if not os.path.exists(EXE):
        sys.exit(f"missing {EXE} — run: dune build research/strategies/chandelier.exe")
    blob = b"".join(struct.pack("<qdddd", *b) for b in bars)
    proc = subprocess.run([EXE, "backtest", "--binary", *(cost_argv or [])], input=blob, capture_output=True)
    if proc.returncode != 0:
        sys.exit(f"OCaml exited {proc.returncode}: {proc.stderr.decode(errors='replace')}")
    data, _ = columns.read(proc.stdout)
    names = [name[4:] for name in data if name.startswith("obs.")]
    probes = {name: data[f"obs.{name}"].tolist() for name in names}
    ohlc = np.column_stack([data[k] for k in ("open", "high", "low", "close")]).tolist()
    filled = [False] * len(data["close"])
    for bar in data["fill.bar"].astype(int).tolist():
        filled[bar] = True
    return names, probes, ohlc, filled, proc.stderr.decode(errors="replace").strip()


def _ohlc_problems(bars, ohlc):
    """The report must echo the bars it was fed (cells are %.10g rounded)."""
    return [
        f"OHLC MISMATCH bar {i + 1}: ocaml={row} input={bar[1:5]}"
        for i, (bar, row) in enumerate(zip(bars, ohlc))
        if any(abs(want - got) > 1e-9 * max(abs(want), 1.0) for want, got in zip(bar[1:5], row))
    ]


def _column_diff(name, observed, expected, limit):
    """Compare a probe with its reference over the first `limit` bars:
    (worst relative difference, mismatch messages)."""
    worst, problems = 0.0, []
    for i, (got, want) in enumerate(zip(observed[:limit], expected[:limit])):
        want = math.nan if want is None else want
        if math.isnan(got) and math.isnan(want):
            continue
        if math.isnan(got) != math.isnan(want):
            problems.append(f"PENDING MISMATCH {name} bar {i + 1}: ocaml={got} py={want}")
            continue
        rel = abs(got - want) / max(abs(want), 1e-12)
        worst = max(worst, rel)
        if rel > 1e-9:
            problems.append(f"VALUE MISMATCH {name} bar {i + 1}: ocaml={got} py={want}")
    return worst, problems


def _first_present(column):
    """1-based number of the first bar that has a value, or None."""
    return next((i + 1 for i, v in enumerate(column) if v is not None and not math.isnan(v)), None)


def check_signals(config):
    bars = gen_bars()
    names, probes, ohlc, filled, stderr = run_ocaml(bars, config.argv())
    ref = reference(bars, config.lot_size, config.initial_balance)

    print(f"data: {len(bars)} synthetic bars (seed={SEED}); OCaml: {stderr}")
    print(f"price range: close {min(b[4] for b in bars):.2f} .. {max(b[4] for b in bars):.2f}\n")

    problems = _ohlc_problems(bars, ohlc)
    print(f"{'signal':<14} {'1st present bar':>15} {'expected':>9} {'last value':>14} {'max rel diff':>12}")
    first_fill = next((i for i, f in enumerate(filled) if f), len(bars))
    skipped = [name for name in names if name in FILL_DEPENDENT]
    worst_rel, worst = 0.0, None
    for name in names:
        if name in skipped:
            print(f"{name:<14} {'-':>15} {'-':>9} {'-':>14} {'skipped':>12}  (needs ledger)")
            continue
        observed = probes[name]
        # sizing reads Account.realised_pnl, so the reference is only valid flat
        limit = first_fill if name == "tradecon" else len(bars)
        rel, column_problems = _column_diff(name, observed, ref[name], limit)
        problems += column_problems
        if rel > worst_rel:
            worst_rel, worst = rel, name
        first_ocaml, first_py = _first_present(observed), _first_present(ref[name])
        flag = "" if first_ocaml == first_py else "  <-- WARMUP MISMATCH"
        if name == "tradecon":
            flag += f"  (checked bars 1..{limit}, flat)"
        last = observed[limit - 1] if limit else math.nan
        print(f"{name:<14} {str(first_ocaml):>15} {str(first_py):>9} {last:>14.4f} {rel:>12.2e}{flag}")

    print()
    if skipped:
        print(f"position-dependent probes not replayed: {', '.join(skipped)}\n")
    for problem in problems[:4]:
        print(f"  {problem}")
    if problems:
        print(f"RESULT: {len(problems)} mismatch(es); worst rel diff {worst_rel:.3e} at {worst}")
        sys.exit(1)
    print(f"RESULT: all {first_fill} flat bars x {len(names) - len(skipped)} probes match "
          f"(worst rel diff {worst_rel:.3e})")
