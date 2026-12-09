"""Market-data scenarios and end-to-end analysis orchestration."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import numpy as np

from .backtest import ROOT, BacktestError, BacktestResult, Bar, run_backtest
from .costs import CostConfig
from .ledger import AccountSeries, replay, sign
from .metrics import Performance, analyze

RAW = ROOT / "data" / "raw"
EMITTERS = ROOT / "research" / "emitters"
FUTURES_CSV = RAW / "new_data.csv"
FUTURES_EMITTER = EMITTERS / "ohlc_csv_emitter.py"
SYNTHETIC_EMITTER = EMITTERS / "synthetic_events_emitter.py"
OPTIONS_FRONT_CSV = RAW / "nifty_atm_month1.csv"
OPTIONS_NEXT_CSV = RAW / "nifty_atm_month2.csv"
ROLL_GAP = "roll_gap"


@dataclass(frozen=True, slots=True)
class FuturesMarket:
    data_path: Path
    data_label: str
    source_timezone: str
    currency: str
    lot_size: float | None = None
    default_preset: str | None = None


FUTURES_MARKETS = {
    "nifty": FuturesMarket(
        data_path=FUTURES_CSV,
        data_label="new_data.csv",
        source_timezone="IST",
        currency="INR",
    ),
    "btcusdt": FuturesMarket(
        data_path=RAW / "BTCUSDT_30m_futures.csv",
        data_label="BTCUSDT 30-minute futures (BTCUSDT_30m_futures.csv)",
        source_timezone="UTC",
        currency="USDT",
        lot_size=1.0,
        default_preset="none",
    ),
    "ethusdt": FuturesMarket(
        data_path=RAW / "ETHUSDT_30m_futures.csv",
        data_label="ETHUSDT 30-minute futures (ETHUSDT_30m_futures.csv)",
        source_timezone="UTC",
        currency="USDT",
        lot_size=1.0,
        default_preset="none",
    ),
    "es": FuturesMarket(
        data_path=RAW / "es.csv",
        data_label="ES 30-minute futures (es.csv)",
        source_timezone="UTC",
        currency="USD",
        lot_size=50.0,
        default_preset="none",
    ),
    "nq": FuturesMarket(
        data_path=RAW / "nq.csv",
        data_label="NQ 30-minute futures (nq.csv)",
        source_timezone="UTC",
        currency="USD",
        lot_size=20.0,
        default_preset="none",
    ),
    "jpn225": FuturesMarket(
        data_path=RAW / "jpn225_2001_2026_30min.csv",
        data_label="JPN225 30-minute futures (jpn225_2001_2026_30min.csv)",
        source_timezone="JST",
        currency="JPY",
        lot_size=1.0,
        default_preset="none",
    ),
}
FUTURES_SYMBOLS = tuple(FUTURES_MARKETS)
OHLC_CHOICES = {"spot": ("full", "close-only"), "synthetic": ("close", "extrema", "close-signal")}


@dataclass(frozen=True, slots=True)
class Scenario:
    kind: str
    emitter: Path
    data_paths: tuple[Path, ...]
    data_label: str
    ohlc: str = "native"
    symbol: str | None = None
    currency: str = "INR"
    emitter_args: tuple[str, ...] = ()
    roll_sessions_before: int = 1

    @property
    def data_path(self) -> Path:
        return self.data_paths[0]

    @property
    def slug(self):
        if self.kind == "futures" and self.symbol not in (None, "nifty"):
            return f"futures-{self.symbol}"
        if self.kind == "spot":
            return f"spot-{self.ohlc}"
        if self.kind == "synthetic":
            roll = f"-roll-t{self.roll_sessions_before}" if self.roll_sessions_before != 1 else ""
            return f"synthetic-{self.ohlc}{roll}"
        return self.kind


@dataclass(slots=True)
class ScenarioResult:
    scenario: Scenario
    strategy: str
    backtest: BacktestResult  # the engine's columns
    bars: list[Bar]
    account: AccountSeries
    performance: Performance
    trade_log: list[dict]


def make_scenario(kind: str, *, symbol=None, ohlc=None, roll_sessions_before=1) -> Scenario:
    if kind == "futures":
        symbol = symbol or "nifty"
        if symbol not in FUTURES_MARKETS:
            choices = ", ".join(FUTURES_SYMBOLS)
            raise ValueError(f"unknown futures symbol {symbol!r}; choose {choices}")
        market = FUTURES_MARKETS[symbol]
        return Scenario(
            kind="futures",
            emitter=FUTURES_EMITTER,
            data_paths=(market.data_path,),
            data_label=market.data_label,
            symbol=symbol,
            currency=market.currency,
            emitter_args=(
                "--csv",
                str(market.data_path),
                *(("--resample-30m",) if symbol in ("es", "nq") else ()),
                *(("--skip-invalid",) if symbol == "jpn225" else ()),
                "--source-timezone",
                market.source_timezone,
            ),
        )
    if symbol is not None:
        raise ValueError("--symbol is only available for futures")
    if kind == "spot":
        ohlc = ohlc or OHLC_CHOICES["spot"][0]
        if ohlc not in OHLC_CHOICES["spot"]:
            raise ValueError("spot OHLC must be 'full' or 'close-only'")
        filename = "spot_full_ohlc_emitter.py" if ohlc == "full" else "spot_close_only_emitter.py"
        return Scenario(
            kind="spot",
            emitter=EMITTERS / filename,
            data_paths=(RAW / "nifty50_1min.csv",),
            data_label=f"NIFTY spot 30-minute {ohlc} OHLC",
            ohlc=ohlc,
        )
    if kind == "extra":
        return Scenario(
            kind="extra",
            emitter=EMITTERS / "spot_nifty_1m_emitter.py",
            data_paths=(RAW / "nifty50_1min.csv",),
            data_label="NIFTY spot 1-minute OHLC",
        )
    if kind == "synthetic":
        ohlc = ohlc or OHLC_CHOICES["synthetic"][0]
        if ohlc not in OHLC_CHOICES["synthetic"]:
            raise ValueError("synthetic OHLC must be 'close', 'extrema' or 'close-signal'")
        if roll_sessions_before < 0:
            raise ValueError("--roll-sessions-before must be non-negative")
        return Scenario(
            kind="synthetic",
            emitter=SYNTHETIC_EMITTER,
            data_paths=(OPTIONS_FRONT_CSV, OPTIONS_NEXT_CSV),
            data_label=f"option-derived synthetic futures ({ohlc})",
            ohlc=ohlc,
            emitter_args=("--ohlc", ohlc, "--roll-sessions-before", str(roll_sessions_before)),
            roll_sessions_before=roll_sessions_before,
        )
    raise ValueError(f"unknown scenario {kind!r}")


def _engine_args(scenario: Scenario, config: CostConfig) -> list[str]:
    args = config.argv()
    if scenario.kind == "synthetic":
        args += ["--instrument", "synthetic"]
    return args


def _benchmark(columns: dict[str, np.ndarray], initial: float) -> list[float]:
    """Buy and hold the traded price series, skipping each roll's carry jump."""
    close = columns["close"]
    gap = np.nan_to_num(columns.get(ROLL_GAP, np.zeros_like(close)))
    growth = (close[1:] - gap[1:]) / close[:-1]
    return (initial * np.concatenate(([1.0], np.cumprod(growth)))).tolist()


def run_scenario(
    scenario: Scenario,
    *,
    strategy: str,
    config: CostConfig,
    rf=0.0,
    mar=0.0,
    trials=0,
    initial_source="cost configuration",
    use_cache=True,
    include_benchmark=True,
) -> ScenarioResult:
    result = run_backtest(
        strategy,
        _engine_args(scenario, config),
        emitter=scenario.emitter,
        data_paths=scenario.data_paths,
        emitter_args=scenario.emitter_args,
        use_cache=use_cache,
    )
    bars = result.bars
    if not any(bar.fills for bar in bars):
        raise BacktestError("no fills found in strategy output")
    account = replay(bars, config.initial_balance)
    benchmark = _benchmark(result.columns, config.initial_balance) if include_benchmark else None
    cost_model = config.label()
    if scenario.kind == "synthetic":
        cost_model = (
            "option-derived synthetic futures + option costs + expiry rollover"
            if config.preset != "none"
            else "option-derived synthetic futures + expiry rollover, no costs"
        )
    performance = analyze(
        bars,
        account=account,
        initial=config.initial_balance,
        strategy=strategy,
        data=scenario.data_label,
        cost_model=cost_model,
        rf=rf,
        mar=mar,
        trials=trials,
        initial_source=initial_source,
        benchmark_equity=benchmark,
    )
    return ScenarioResult(
        scenario=scenario,
        strategy=strategy,
        backtest=result,
        bars=bars,
        account=account,
        performance=performance,
        trade_log=trade_log(bars),
    )


def trade_log(bars):
    """One entry per fill, with reversals split into their close and open."""
    entries = []
    position = 0.0
    for bar in bars:
        for fill in bar.fills:
            delta = fill.side * fill.qty
            closing = position != 0 and sign(position) == -sign(delta)
            reversing = closing and abs(delta) > abs(position)
            parts = [("CLOSE" if closing else "OPEN", fill.qty, fill.fee)]
            if reversing:
                closed_quantity = abs(position)
                closed_fee = fill.fee * closed_quantity / fill.qty
                parts = [
                    ("CLOSE", closed_quantity, closed_fee),
                    ("OPEN", fill.qty - closed_quantity, fill.fee - closed_fee),
                ]
            for action, quantity, fee in parts:
                entries.append({
                    "timestamp": bar.dt,
                    "action": action,
                    "side": "BUY" if fill.side > 0 else "SELL",
                    "qty": quantity,
                    "price": fill.price,
                    "fee": fee,
                    "tag": fill.tag,
                })
            position += delta
    return entries
