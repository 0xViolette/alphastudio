"""Native execution, with decisions supplied once per completed bar."""

import os
import subprocess
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

from analytics.backtest import _emitter_payload, read_result
from analytics.costs import CostConfig
from analytics.scenarios import backtest_args, make_scenario

ROOT = Path(__file__).resolve().parents[2]
TMP = ROOT / ".scratch/nifty_ml"
OUT = ROOT / "reports/nifty_ml"
for p in (TMP, OUT):
    p.mkdir(exist_ok=True, parents=True)
os.environ["ALPHASTUDIO_CACHE_DIR"] = str(TMP / "cache")
CAP = 3000000


@lru_cache(None)
def inputs(kind):
    s = make_scenario("futures") if kind == "futures" else make_scenario("synthetic", ohlc=kind)
    return s, _emitter_payload(s.emitter, data_paths=s.data_paths, use_cache=True, emitter_args=s.emitter_args)


def run(kind, signals=None, slip=1, start=None, end=None, path_bytes=None, capital=CAP):
    s, payload = inputs(kind)
    preset, values = (
        ("futures", {"slip_ticks": slip, "slip_range_pct": slip})
        if kind == "futures"
        else ("synthetic_futures", {"opt_slip_pct": 0.5 * slip, "opt_slip_ticks": 0})
    )
    config = CostConfig(preset, values, 65, capital, start, end)
    env = os.environ.copy()
    exe = "strategies/chandelier.exe"
    if signals is not None:
        exe = "research/nifty_ml/policy.exe"
        path = TMP / f"policy-{os.getpid()}.txt"
        np.savetxt(path, signals, fmt="%.10f")
        env["NIFTY_POLICY"] = str(path)
    proc = subprocess.run(
        [str(ROOT / "_build/default" / exe), "backtest", "--binary", *backtest_args(s, config)],
        input=payload if path_bytes is None else path_bytes,
        capture_output=True,
        env=env,
        check=False,
    )
    if proc.returncode:
        raise RuntimeError(proc.stderr.decode()[-1200:])
    r = read_result(proc.stdout)
    ix = pd.DatetimeIndex(b.dt for b in r.bars)
    if signals is not None:
        assert ix.equals(signals.index)
        np.testing.assert_allclose(r.observations["side"], signals.side)
    return r, ix


def read(kind):
    r, ix = run(kind)
    df = pd.DataFrame({k: r.columns[k] for k in ["open", "high", "low", "close"]}, index=ix)
    df["gap"] = np.nan_to_num(r.columns.get("roll_gap", np.zeros(len(ix))))
    df.to_pickle(TMP / f"{kind}.pkl")
    print(kind, len(df), ix[0], ix[-1], df.gap.ne(0).sum(), ix.is_unique, flush=True)
    return df


if __name__ == "__main__":
    for k in ("futures", "extrema", "close"):
        read(k)
