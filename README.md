# AlphaStudio

A systematic trading research and backtesting workspace.

## Layout

- `rheo/` — Rheo dataflow DSL (OCaml), see `rheo/README.md`
- `rheo-ta/` — technical indicators built from Rheo combinators (OCaml)
- `rheo-trading/` — strategy surface, ledger, working orders, bar-path execution, costs, the stepper that feeds each closed bar to a strategy, and the incremental backtest shared by backtest and live runs (OCaml)
- `rheo-backtest/` — offline runs: stdin decoding, CLI, CSV reports (OCaml)
- `rheo-live/` — the strategy process: a strategy served to the live engine in lockstep, and its shadow backtest (OCaml)
- `research/` — strategy executables, data emitters and ingestion, see `research/README.md`
- `market/` — the market's rules for live runs: instruments, calendar and rollovers, bars, the synthetic future, history, fees (Python)
- `live/` — the `live` command: the engine, order management, the shell, the Nubra feed and venue, run views and wizard (Python)
- `analytics/` — Python accounting, analysis, the analytics server, and self-contained HTML reports
- `ui/` — the analytics UI (SolidJS)
- `design/` — the design kit: themes, components, fonts and chart theme shared by the UI and the HTML reports
- `protocol/` — the binary formats and protocols between the pieces
- `docs/` — architecture decision records (`docs/adr/`) and agent notes
- `GLOSSARY.md` — the project's vocabulary
- `data/raw/` — market data (local-only)
- `reports/`, `runs/` — generated reports and live runs (local-only)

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

Each strategy in `research/strategies/` is one executable with subcommands:

```sh
dune exec research/strategies/chandelier.exe -- backtest [cost/date options] < ohlc.bin > out.csv
_build/default/research/strategies/chandelier.exe serve     # the strategy process, started by `uv run live`, below
_build/default/research/strategies/chandelier.exe shadow    # a live run's shadow backtest, from its logged bars
```

`backtest` reads the binary OHLC stream from `protocol/ohlc.md` on stdin and writes the per-bar CSV report. `serve` and `shadow` speak the strategy protocol (`protocol/strategy.md`).

## Live execution

`uv run live` trades a strategy on live NIFTY option data from Nubra. It builds the strategy, logs in to Nubra (the first login of the day asks for an OTP), and runs the strategy executable as the strategy process (`serve`). The Python engine in `live/` owns the market data, bars, rollovers and order management, and asks the strategy process only for its decisions:

```sh
uv run live                                  # a wizard: asks what to do, then does it
uv run live paper --strategy S               # paper trade on Nubra UAT
uv run live trade --strategy S --capital C   # real money on Nubra PROD (asks first; --capital for a fresh run)
uv run live report [RUN]                     # a run's fills, P&L and live-vs-backtest decisions
uv run live reset --strategy S               # clear a halt (--prod: in the PROD run)
```

`paper` and `trade` resume the strategy's latest run on their venue when the same build started it; changed code or `--fresh` starts a new run, which the engine allows only when the account is flat. Each run lives in `runs/<venue>/<strategy>/<started-at>/` with its input log and event log; `runs/bars.csv` and `runs/activity.csv` are rebuilt from every run's event log when a run stops and on `report`. Runs and the Nubra credentials (`nubra/`) are local-only. Paper runs go to Nubra UAT, real-money runs to Nubra PROD, which only trades from the static IP registered with Nubra. The vocabulary is in `GLOSSARY.md`, the architecture decisions in `docs/adr/`, the strategy protocol in `protocol/strategy.md` and the run directory in `protocol/events.md`.

## Analytics UI

```sh
uv run analytics ui            # http://127.0.0.1:8765, opens the browser
```

The UI starts backtests (scenario, strategy, costs, dates), lists the saved ones in a sidebar, and shows each one in four tabs:

- **Report:** the full performance report.
- **Trades:** every round trip; click one to open it in Debug.
- **Debug:** candles with fills, observations, working-order levels, position, and a bar inspector.
- **Monte Carlo:** started from the tab.

Press ⌘K for the command palette, `N` for a new backtest, `J`/`K` to move through backtests and `1`–`4` for the tabs. In Debug, `←`/`→` step bars, `[`/`]` jump between fills and `F` goes fullscreen. Tick two or more backtests to compare them. A finished backtest's header offers **Export HTML** (the self-contained report) and **Export trades CSV**; both are written when the run finishes, or built on first request for a backtest saved earlier. Each backtest is saved in `reports/backtests/<id>/` and can be renamed, annotated, re-run or deleted. Backtests and Monte Carlo analyses run one at a time in the background.

All styling comes from the design kit in `design/` (themes, components, fonts, chart theme), which the app and the exported HTML reports share; see `design/README.md`. The frontend lives in `ui/` (SolidJS 2, Vite, TypeScript, Bun). `uv run analytics ui` rebuilds it when its sources change. For hot reload, run `bun run dev` in `ui/` next to the server. See ADR 0008.

## Analytics

Run commands from the repository root with `uv run`:

```sh
uv run analytics report futures --strategy chandelier
uv run analytics report futures --symbol btcusdt --strategy chandelier
uv run analytics report futures --symbol ethusdt --strategy chandelier
uv run analytics report futures --symbol jpn225 --strategy chandelier
uv run analytics report spot --strategy chandelier --ohlc full
uv run analytics report spot --strategy chandelier --ohlc close-only
uv run analytics report extra --strategy mean_revert --costs none
uv run analytics report synthetic --strategy chandelier
uv run analytics report synthetic --strategy chandelier --ohlc extrema
uv run analytics report synthetic --strategy chandelier --ohlc extrema --roll-sessions-before 1
```

After `source .venv/bin/activate`, omit `uv run` and use `analytics` directly.

Bare `uv run analytics` asks whether to run a report or a Monte Carlo analysis, then launches the matching wizard. `analytics report` and `analytics montecarlo` enter either wizard directly, while a scenario supplied on the command line remains preselected. The wizards cover scenario variants, strategy, costs, dates, and report output. Only the futures scenario asks for a symbol: NIFTY (the default), BTCUSDT, ETHUSDT, ES, NQ, or JPN225. Spot, synthetic, and extra runs never show that prompt. The extra scenario reads NIFTY spot one-minute bars directly from `nifty50_1min.csv` without resampling. Advanced statistical and account settings remain available as command-line flags without adding wizard prompts.

Reports accept cost, date-window, and statistical options. Futures defaults remain NIFTY with the NSE cost model and lot size 65. BTCUSDT and ETHUSDT read their UTC Binance CSVs, default to no costs and lot size 1, and retain the same numerical initial-balance default. JPN225 reads its JST futures CSV, skips invalid OHLC rows, and defaults to no costs and lot size 1 in JPY. Its optional `japan_futures` model uses Nikkei 225 mini specifications (lot size 100, JPY 5 tick) and IBKR Japan fixed pricing of JPY 40 per contract per side, including exchange, clearing, and consumption tax. Monte Carlo metadata labels account values in each market's currency. Wizard date windows and report sessions remain IST. Use `--output PATH` for a self-contained HTML report and `--trade-log PATH` for a trade CSV. Every HTML report includes account-equity and underwater curves with zoom, fit, and fullscreen controls, plus rolling Sharpe/Sortino/volatility/beta, EOY benchmark comparisons, the ten worst drawdowns, log-return and volatility-matched charts, and return distributions. Add `--chart` to include interactive candles. Without `--output`, the report is printed to the terminal with color when supported. Noninteractive reports require `--strategy`.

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

`--write` writes `reports/<scenario-slug>/<strategy>_montecarlo.html`; `--output PATH` overrides it. The HTML is fully self-contained and embeds the vendored Lightweight Charts build. Parsed option CSVs and emitter bytes are cached outside the repository (default `~/.cache/alphastudio`, override with `ALPHASTUDIO_CACHE_DIR`) to cut cold-start time. Strategy results are never cached; every run executes a fresh backtest. Pass `--no-cache` to bypass the cache.

Synthetic runs are simulated entirely by the OCaml backtest (`--instrument synthetic`), fed by `research/emitters/synthetic_events_emitter.py` (format in `protocol/synthetic.md`). Signals come from the ATM synthetic price (strike + call − put); fees and slippage are priced from the real leg premiums; open positions roll to the next month at 15:20 on expiry day, or `--roll-sessions-before N` sessions earlier; and at each roll the strategy's signal history is back-adjusted by the roll gap, so the monthly carry jump is not mistaken for a move (ADR 0006, ADR 0007).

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

## Dhan ingestion

Local-only: `research/ingest/dhan/` is its own uv project and is not tracked.

```sh
cd research/ingest/dhan
uv run python fetch_csv.py
```
