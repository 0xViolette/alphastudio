# AlphaStudio

A systematic trading research and backtesting workspace.

## Layout

**Trade and research**

- `strategies/` — the strategies, one file each; how to write one is in `strategies/README.md`
- `research/` — data emitters, data fetching, studies and notes, see `research/README.md`

**Programs**

- `live/` — the `live` command: the live engine, order management, the Nubra feed and venue, run views and wizard (Python)
- `analytics/` — the `analytics` command: backtests, accounting, reports, Monte Carlo and the UI's server (Python)
- `ui/` — the analytics UI (SolidJS), with the design kit it shares with the HTML reports in `ui/design/`

**What they are built on**

- `rheoverse/` — the OCaml side:
  - `rheo/` — the Rheo dataflow DSL, see `rheoverse/rheo/README.md`
  - `rheo-ta/` — technical indicators
  - `rheo-trading/` — what a strategy sees, and the ledger, orders, costs and stepper shared by backtest and live runs
  - `rheo-backtest/` — offline runs: stdin decoding, CLI, CSV reports
  - `rheo-live/` — the strategy process of a live run, and its shadow backtest
- `marketdata/` — the market data library: minutes from Fyers and Nubra, checked against the exchanges' files (Python)
- `market/` — the market's rules: instruments, calendar and rollovers, bars, the synthetic future, history, fees (Python)
- `workspace/` — where things are in this repository, and building a strategy (Python)

**Docs**

- `GLOSSARY.md` — the project's vocabulary
- `docs/` — decisions (`adr/`), the formats between the pieces (`protocol/`) and agent notes (`agents/`)

**Local only, not in git**

- `data/market/` — all market data, fetched or recorded live, as `<market>/<instrument>/<resolution>/` (ADR 0019)
- `runs/`, `reports/` — live runs; saved backtests and reports
- `nubra/` — the Nubra credentials

## Bootstrap

```sh
./scripts/bootstrap.sh
uv sync
```

The bootstrap creates the local `_opam` switch (OCaml 5.5.2, Dune 3.24.2, ocamlformat 0.29.0). `uv sync` creates the Python environment and installs the `analytics` command.

## Build and test

```sh
dune build
dune runtest
uv run python -m unittest discover -s analytics/tests -t . -v
uv run python -m unittest discover -s live -t .
uv run python -m unittest discover -s market -t .
```

## Strategy executables

Each strategy in `strategies/` is one executable with subcommands:

```sh
dune exec strategies/chandelier.exe -- backtest [cost/date options] < ohlc.bin > out.csv
_build/default/strategies/chandelier.exe serve     # the strategy process, started by `uv run live`, below
_build/default/strategies/chandelier.exe shadow    # a live run's shadow backtest, from its logged bars
```

`backtest` reads the binary OHLC stream from `docs/protocol/ohlc.md` on stdin and writes the per-bar CSV report. `serve` and `shadow` speak the strategy protocol (`docs/protocol/strategy.md`).

## Live execution

`uv run live` trades a strategy on live NIFTY option data from Nubra. It builds the strategy, logs in to Nubra (the first login of the day asks for an OTP), and runs the strategy executable as the strategy process (`serve`). The Python engine in `live/` owns the market data, bars, rollovers and order management, and asks the strategy process only for its decisions:

```sh
uv run live                                  # a wizard: asks what to do, then does it
uv run live paper --strategy S               # paper trade on Nubra UAT
uv run live trade --strategy S --capital C   # real money on Nubra PROD (asks first; --capital for a fresh run)
uv run live status [RUN]                     # whether it answers, its position, its orders
uv run live fetch-futures [RUN]              # after the close: store its sessions' NIFTY futures prices
uv run live report [RUN]                     # a run's fills, P&L and live-vs-backtest decisions
uv run live reset --strategy S               # clear a halt (--prod: in the PROD run)
```

`paper` and `trade` resume the strategy's latest run on their venue when the same build started it; changed code or `--fresh` starts a new run, which the engine allows only when the account is flat. In the week before a rollover, the start asks whether the market is open on its day; a "no" moves it to the session before (ADR 0020). Each run lives in `runs/<venue>/<strategy>/<started-at>/` with its input log and event log; the ticks it received go to the market store, in `data/market/nse/nifty/tape/`. Runs and the Nubra credentials (`nubra/`) are local-only. Paper runs go to Nubra UAT, real-money runs to Nubra PROD, which only trades from the static IP registered with Nubra. The vocabulary is in `GLOSSARY.md`, the architecture decisions in `docs/adr/`, the strategy protocol in `docs/protocol/strategy.md` and the run directory in `docs/protocol/events.md`.

## Analytics UI

```sh
uv run analytics ui            # http://127.0.0.1:8765, opens the browser
```

The UI starts backtests (scenario, strategy, costs, dates), lists the saved ones and the live runs on its home page, and shows each backtest in four tabs:

- **Report:** the full performance report.
- **Trades:** every round trip; click one to open it in Debug.
- **Debug:** candles with fills, observations, working-order levels, position, and a bar inspector.
- **Monte Carlo:** started from the tab.

Press ⌘K for the command palette, `N` for a new backtest, `J`/`K` to move through backtests and `1`–`4` for the tabs. In Debug, `←`/`→` step bars, `[`/`]` jump between fills and `F` goes fullscreen. Tick two or more backtests to compare them. A finished backtest's header offers **Export HTML** (the self-contained report) and **Export trades CSV**; both are written when the run finishes, or built on first request for a backtest saved earlier. Each backtest is saved in `reports/backtests/<id>/` and can be renamed, annotated, re-run or deleted. Backtests and Monte Carlo analyses run one at a time in the background.

All styling comes from the design kit in `ui/design/` (themes, components, fonts, chart theme), which the app and the exported HTML reports share; see `ui/design/README.md`. The frontend lives in `ui/` (SolidJS 2, Vite, TypeScript, Bun). `uv run analytics ui` rebuilds it when its sources change. For hot reload, run `bun run dev` in `ui/` next to the server. See ADR 0008.

## Analytics

Run commands from the repository root with `uv run`:

```sh
uv run analytics report futures --strategy chandelier
uv run analytics report futures --symbol btcusdt --strategy chandelier
uv run analytics report futures --symbol ethusdt --strategy chandelier
uv run analytics report futures --symbol jpn225 --strategy chandelier
uv run analytics report spot --strategy chandelier --ohlc full
uv run analytics report spot --strategy chandelier --ohlc close-only
uv run analytics report spot-1m --strategy mean_revert --costs none
uv run analytics report synthetic --strategy chandelier
uv run analytics report synthetic --strategy chandelier --ohlc close
uv run analytics report synthetic --strategy chandelier --roll-sessions-before 0
```

After `source .venv/bin/activate`, omit `uv run` and use `analytics` directly.

Bare `uv run analytics` asks whether to run a report or a Monte Carlo analysis, then launches the matching wizard. So do `analytics report` and `analytics montecarlo` when the scenario or `--strategy` is missing, asking only for what was not given. With both given nothing is asked, and the rest takes its defaults. The wizards cover scenario variants, strategy, costs, dates, and report output. Only the futures scenario asks for a symbol: NIFTY (the default), BTCUSDT, ETHUSDT, ES, NQ, or JPN225. Spot, spot-1m and synthetic runs never show that prompt. The spot-1m scenario reads NIFTY spot one-minute bars directly, without resampling. Advanced statistical and account settings remain available as command-line flags without adding wizard prompts.

Reports accept cost, date-window, and statistical options. Futures defaults remain NIFTY with the NSE cost model and lot size 65. BTCUSDT and ETHUSDT default to no costs and lot size 1, and retain the same numerical initial-balance default. JPN225 skips invalid OHLC rows, and defaults to no costs and lot size 1 in JPY. Its optional `japan_futures` model uses Nikkei 225 mini specifications (lot size 100, JPY 5 tick) and IBKR Japan fixed pricing of JPY 40 per contract per side, including exchange, clearing, and consumption tax. Monte Carlo metadata labels account values in each market's currency. Wizard date windows and report sessions remain IST. Use `--output PATH` for a self-contained HTML report and `--trade-log PATH` for a trade CSV. Every HTML report includes account-equity and underwater curves with zoom, fit, and fullscreen controls, plus rolling Sharpe/Sortino/volatility/beta, EOY benchmark comparisons, the ten worst drawdowns, log-return and volatility-matched charts, and return distributions. Add `--chart` to include interactive candles. Without `--output`, the report is printed to the terminal with color when supported.

Monte Carlo runs reuse one completed backtest and resample whole sessions of bar-level mark-to-market account returns. Whole-session circular blocks preserve intraday stop sequences and session-attached overnight gaps; multi-day holds and expiry-rollover sequences are preserved within each block, but block joins do not replay strategy state or sizing feedback. The primary run defaults to 10,000 paths, 10-session blocks, and seed `20261119`; use `--paths`, `--block`, and `--seed` to change them. `--no-sensitivity` skips block-length and daily cross-checks. The report includes:

- equity and underwater percentile fans with sampled paths and the historical path;
- CAGR, drawdown, Sharpe, Sortino, Calmar, and volatility distributions with percentiles and percentile ranks;
- a risk–return cloud, probability ladder with binomial standard errors, and horizon risk;
- bar-level and daily block-length sensitivity, a stationary-bootstrap cross-check, and autocorrelation diagnostics;
- a closed-trade block-bootstrap cross-check, including geometric growth per trade, and a cost/tail/concentration insight set.

```sh
uv run analytics montecarlo synthetic --strategy chandelier_35_fix \
  --ohlc extrema --costs synthetic_futures \
  --fee-per-order 20 --opt-slip-ticks 0 --opt-slip-pct 0.5 \
  --paths 10000 --block 10 --seed 20261119 --write
```

`--write` writes `reports/<scenario-slug>/<strategy>_montecarlo.html`; `--output PATH` overrides it. The HTML is fully self-contained and embeds the vendored Lightweight Charts build. Emitter output and backtest results are cached outside the repository (default `~/.cache/alphastudio`, override with `ALPHASTUDIO_CACHE_DIR`), keyed by content: a rebuilt strategy or a changed input runs a fresh backtest, and only the most recently used are kept. Pass `--no-cache` to bypass the cache.

Synthetic bars use each minute's highs and lows (`--ohlc extrema`, the default), as live runs build theirs; `close` uses only the minute closes. Synthetic runs are simulated entirely by the OCaml backtest (`--instrument synthetic`), fed by `research/emitters/synthetic_events_emitter.py` (format in `docs/protocol/synthetic.md`). Signals come from the ATM synthetic price (strike + call − put); fees and slippage are priced from the real leg premiums; open positions roll to the next month at 15:20 one session before expiry, as live runs do (`--roll-sessions-before N` changes it; 0 is expiry day); and at each roll the strategy's signal history is back-adjusted by the roll gap, so the monthly carry jump is not mistaken for a move (ADR 0006, ADR 0007).

Examples:

```sh
analytics report futures --strategy chandelier --from 2024-01-01 --till 2024-12-31
analytics report futures --strategy chandelier --output reports/chandelier.html --chart
analytics report synthetic --strategy chandelier --costs synthetic_futures
```

Additional diagnostics:

```sh
analytics benchmark --strategy chandelier
analytics check-signals
```

## Fetching market data

**The market data library** (`marketdata/`, ADR 0023) is for every NSE and BSE future and option, their shares and indices, and MCX's futures, by the minute; `status` says how much of it is there. Stop a command at any time: the same one carries on from the last saved answer.

```sh
alias data='uv run --with pyarrow python -m marketdata'
data login              # Nubra's OTP and Fyers' page, once a day
data update             # each evening after 16:00: the last sessions from Nubra, about 45 minutes
data backfill           # the past from Fyers: shares and indices; with --prime every expired contract too
data status             # what is left to download
data check --files      # each day against the exchange's own file, and each file against its checksum
```

Nubra keeps seconds for 7 days, so run `update` at least once a week. It doesn't start while a live run has the account. On weekdays neither download runs from 08:30 to 16:00, to leave the Mac to the live run; `--holiday` allows it. Fyers' keys go in `fyers/.env` as `FYERS_APP_ID` and `FYERS_SECRET`.

```python
from datetime import date
from marketdata.contracts import Contract
from marketdata.read import bars, incomplete

bars(Contract("NIFTY", "20261229"), date(2026, 12, 21), date(2026, 12, 24), "30m")
bars(Contract("SENSEX", "20261224", 8_210_000, "PE"), date(2026, 12, 21), date(2026, 12, 24), exchange="bse")  # strikes are in paise
incomplete("nse", "options")  # the days that no source has whole
```

Days that failed their check are left out with a warning; `everything=True` includes them. Shares have the prices they traded at that day, so a split shows as a jump.

**The other fetchers** each carry on from what the market store has:

```sh
uv run python research/ingest/binance/fetch_binance_futures.py BTCUSDT   # or ETHUSDT
```

Dhan is local-only: `research/ingest/dhan/` is its own uv project and is not tracked.

```sh
cd research/ingest/dhan
uv run python fetch_nifty50_1min.py    # the NIFTY 50 index
uv run python fetch_atm_options.py     # NIFTY at-the-money options
```
