# AlphaStudio

Systematic trading research and execution: strategies written once in Rheo, evaluated in backtests and in live runs against a broker.

## Strategy and prices

**Instrument model**:
How a strategy's single price series maps onto real contracts: its price from quotes, which instruments to watch, the baskets that move a position, and what a rollover trades. Either a plain instrument traded at its own prices (futures, spot) or a synthetic option pair. In a live run it is the seam in `market/` (`SyntheticFuture` is the only one so far); live order management and brokers know nothing of it.
_Avoid_: market type, asset class

**Strategy**:
A Rheo program that turns bars and account/position state into order decisions. The same strategy code runs in a backtest and in a live run.
_Avoid_: algo, bot, model

**Synthetic price**:
The futures-equivalent price of a same-strike, same-expiry option pair: strike + call price − put price.
_Avoid_: synthetic future price, parity price

**ATM strike**:
The multiple of 100 nearest the NIFTY index at a given moment (a half rounds up), on the front monthly expiry. Backtests instead use the ATM strike recorded in the historical data. Nubra's option-chain `atm` is the same rounding of the same index (checked 8 Dec 2026), so it is no second source: a live run takes the index stream and opens nothing while it is stale.
_Avoid_: current strike, spot strike

**Cash close**:
15:30 IST, when the cash market and so the NIFTY index stop. F&O trades on past it until **F&O's close**: 15:30 before 3 Aug 2026, 15:40 from then, 15:45 from 7 Dec 2026 (`cal.NSE`, ADR 0021).
_Avoid_: market close (say which)

**Signal bar**:
A 30-minute, clock-aligned bar of synthetic prices that a strategy is stepped with, labelled by its end time. The day's last bar runs past the cash close to F&O's close: 15:00–15:45 (ADR 0021). Each price comes from the ATM pair at that moment, so the bar switches pair whenever the ATM strike moves, even mid-bar; in a live run each leg contributes its bid/ask mid.
_Avoid_: candle, OHLC (when this specific bar is meant)

**Held pair**:
The specific call/put pair an open position is actually held in: the ATM pair at entry, kept until the position is exited or rolled, even as the ATM strike moves.
_Avoid_: position strike, current pair

**Instrument**:
One NIFTY option contract: an expiry, a strike and a right (`CE` call or `PE` put). The Python side has one type for it, `market/instrument.py`, whatever the broker calls it.
_Avoid_: contract, option, leg (a leg is an instrument in an order)

**Working order**:
An order request the stepper installed at the last bar close, waiting for its trigger. Nothing rests at the broker: working orders live only in the strategy process (or the backtest).
_Avoid_: pending order, resting order

**Trigger**:
The moment a working order's price condition is met and the strategy process decides it executes, which it reports as an intent.

**Intent**:
What the strategy process replies when a tick triggers a working order: buy or sell this many lots of the series now, with the order's id and trigger price. The engine turns it into a ticket and answers with what was filled.
_Avoid_: signal, order (for the reply)

**Bar path**:
The price path a backtest assumes inside a bar (open, nearer extreme, other extreme, close), along which working orders trigger and fill.

## Running a strategy

**Backtest**:
Running a strategy over recorded bars with a simulated broker.

**Live run**:
Running a strategy on real-time market data. Either a paper run or a real run. One live run at a time uses an execution venue account.
_Avoid_: production (as the umbrella term), live mode

**Paper run**:
A live run whose orders go to an execution venue where no real money moves: a UAT venue.
_Avoid_: simulation

**Simulated venue**:
An execution venue for tests that fills orders at the touch of the quotes it is fed (`live/simulated.py`). The tests, the golden decision files included, trade against it.
_Avoid_: dry-run, mock broker

**Real run**:
A live run whose orders move real money.
_Avoid_: prod run, live trading

**Stepper**:
The single piece of code that steps a strategy with each closed signal bar and turns its decisions into the working orders for the next bar. The backtest and the strategy process both use it, so back-adjusting at a rollover happens in one place.
_Avoid_: runner, step loop

**Live run directory**:
Where one live run keeps everything it records: `runs/<venue>/<strategy>/<started-at>/`, holding its input log, its event log and the strategy build that started it. A fresh start always makes a new one, and none is ever renamed.
_Avoid_: run folder, paper dir

**Fresh start**:
Starting a new live run: a new live run directory, a new warmup and a ledger at the configured balance. Allowed only when the execution venue account holds no position.

**Resume**:
Continuing a live run after it stopped: the engine's state is rebuilt from the event log's facts, a fresh strategy process is sent the logged conversation again (every reply must equal the logged one), and the bars it missed are backfilled. Allowed only on the exact strategy build that started the run; a changed strategy means a fresh start, while a change to the Python side resumes.
_Avoid_: restart (when resume is meant)

**Run config**:
The parameters a live run trades with: bar size, session hours, roll rule, execution limits, staleness and warmup length, and initial capital. Frozen into the event log's header at a fresh start, so a run's config is a recorded fact.

**Input log**:
What a live run's engine received that is the run's own: its account's events and its clock, each with its place in the live tape. Together with the tape and the fetched history in the market store, it gives every event the engine received, in order, and so reproduces the run.
_Avoid_: ticks file, recording

**Market store**:
All market data, fetched or recorded, kept apart from the backtests and live runs that use it: `data/market/<market>/<instrument>/<resolution>/`. Raw data only; anything derived from it is worked out again.
_Avoid_: raw data folder, database

**Market data library**:
The part of the market store that `marketdata/` keeps: the minutes, and some seconds, of every NSE and BSE future and option, their shares and indices, and MCX's futures, each source in files of its own, with the exchanges' own daily files to hold them against (ADR 0023). A live run neither reads nor writes it.
_Avoid_: database, data lake

**Contract-day**:
One contract, share or index on one day: what the market data library checks, and takes whole from one source. It is *complete* (its bars make the exchange's high, low and volume, without an outage), *differs*, *missing* (the exchange saw trades, the source has none) or *unchecked* (there is no file of the exchange for it).
_Avoid_: gap (the live monitor's)

**Live tape**:
A day's index ticks and option quotes in the order a live run received them, in the market store. One run records it at a time, a PROD run before a UAT run.
_Avoid_: tick file, session tape (the monitor's)

**Event log**:
The append-only record of everything that happened in a live run, written by the Python shell as tagged JSON facts (`docs/protocol/events.md`): each bar record, every intent and what it executed, every order sent and how it closed, rollovers, pauses, halts, resets and alerts. A resume rebuilds the engine from it, and every view of a run reads it, never re-running the strategy.
_Avoid_: journal, snapshot

**Bar record**:
What one step of the stepper produced, as the event log keeps it: the signal bar and its kind (warmup, backfill or live), the working orders installed, the strategy's observed values, and the ledger after the step.
_Avoid_: bar report

**History request**:
The engine asking the market data feed for the index's minute closes, or given options' minute candles (open, high, low, close), over a time range. Warmup and backfill bars are built from the answers by the engine itself, by the backtest's rule for minute candles (a minute's high is K + the call's high − the put's low, its low K + the call's low − the put's high), and so is the bar still open at the start, as far as it got; the live bar carries on from it.

**Backfill**:
The signal bars a resumed live run missed while its engine was stopped, built from history requests and stepped like warmup bars before trading continues. A backfill that fails refuses to start, and so does one with a rollover in the gap that the run's log doesn't hold (ADR 0015).

**Shadow backtest**:
A backtest of a live run's logged signal bars and rollovers, without costs, computed from its event log when a report first needs it. A run report compares live with it. The engine never runs it.
_Avoid_: reference backtest, parity run

**Run report**:
A live run's fills and P&L against its shadow backtest, with the gap split into fees, slippage and a residual.
_Avoid_: daily diff, parity report

**Ledger**:
The strategy process's account of positions, cash and realised P&L, built only from the fills the engine reported to it. It is what the strategy sees as its account and position. The engine keeps its own book of the same fills, and the two must agree after every bar.
_Avoid_: portfolio (for the live record), book

**Leg completion**:
Sending a follow-up order for the missing leg or quantity after a multi-leg order fills only partly, so every leg of the basket ends up equal.
_Avoid_: repair, hedge fix

**Reconciliation**:
Comparing the ledger with the execution venue's reported positions. A disagreement pauses trading, since the positions may lag a fill, and halts it once it has lasted 10 s.

**Pause**:
A temporary stop for a condition that clears by itself; trading resumes automatically. Stale quotes, a closed market, a disconnected venue or positions that disagree with the ledger stop all trading; market data stale in session also asks the feed to reconnect, as soon as the operator hears of it and every 30 s while it stays so, and order updates down in session ask the venue to reconnect them every 30 s. A stale index stops only entries: it picks the strike an entry opens, while an exit is priced by its own pair's quotes. After the cash close the index no longer moves, and counts as fresh if it was fresh then (ADR 0021).

**Halt**:
A persistent stop on new entries that survives restarts and needs an explicit reset, raised when the engine can no longer trust its own state. Risk-reducing exits remain allowed while data is fresh and positions reconcile.
_Avoid_: kill switch, freeze

**Strategy tag**:
The label that marks an engine's orders at the venue, so several engines can share one account.
_Avoid_: strat tag, algo id

**Warmup**:
Feeding historical signal bars to a strategy at a fresh start, only so its indicators have values when trading starts. The engine builds them from history requests. During warmup the strategy is always flat and no fills happen; the ledger starts from the configured balance afterwards.

**Rollover**:
Moving an open position from the expiring option pair to the next month's ATM pair at a configured time before monthly expiry: one session before it, at 15:20. On that day a live run that is flat moves to the next month without waiting, from 09:20, and opens no position in the expiring one (ADR 0022). From a week before, starting a live run asks whether the market is open that day, since a run can't see a holiday coming (ADR 0020). The strategy sees one continuous position; the rollover's P&L and fees still reach its account. It waits for fresh quotes in both months, a fresh index and a connected venue, and halts the run at its deadline without them.
_Avoid_: roll, expiry switch

**Roll gap**:
The difference between the next month's and the expiring month's synthetic price at the moment of a rollover; roughly one month of carry.

**Back-adjusted series**:
The signal-bar history with every bar before each rollover shifted by that rollover's roll gap, so the series is continuous in the currently held contract's terms.
_Avoid_: continuous contract, adjusted prices

## Broker roles

**Market data feed**:
The source of real-time prices for a live run.
_Avoid_: ticker, data source

**Execution venue**:
Where a live run's orders are placed and filled. It may belong to a different broker, or a different environment of the same broker, than the market data feed.
_Avoid_: broker (when the role is meant), exchange

**Environment**:
One of a broker's separate account worlds, such as Nubra UAT or Nubra PROD. Identifiers, orders and positions never cross environments.

**Broker adapter**:
A thin translator between the engine and one broker environment, inside the Python process. It implements the `Feed` protocol (a market data feed), the `Venue` protocol (an execution venue), or both. It knows the broker's API and nothing about strategies, ATM strikes, bars or rollovers.
_Avoid_: connector, gateway, driver

## Live run machinery

**Engine**:
The functional core of a live run, in Python (`live/engine.py`): a pure step from its state and one event (a quote, an order update, a clock tick) to its next state and the effects for the shell to perform, asking the strategy process along the way. It owns the run's phases, pauses, halts, rollover timing and what the strategy process is told and when.
_Avoid_: executor, runner

**Shell**:
The imperative part of a live run (`live/shell.py`): one queue fed by the market data feed and the execution venue, a clock every quarter second, and the effects the engine returns carried out in order, writing the input log and the event log. It decides nothing.

**Fact**:
A line of the event log that a resume rebuilds the engine from (`live/facts.py`): a stepped bar, a triggered intent and what it executed, a rollover's start and its fills, an order the venue closed, a halt, a reset. A conversation with the strategy process counts only once its ending fact is logged.

**Strategy process**:
A strategy executable started as `<strategy>.exe serve` by the engine for a live run. It steps the strategy with each bar, keeps the working orders and decides triggers, keeps the ledger, and back-adjusts at a rollover, with the same code as the backtest. It knows nothing about options, brokers, files or clocks.
_Avoid_: OCaml engine, child, worker

**Strategy protocol**:
The lockstep NDJSON conversation between the engine and the strategy process: one input per line on its stdin, exactly one reply line per input on its stdout (`docs/protocol/strategy.md`).

**Order management**:
The part of the engine that executes a ticket at the execution venue (`live/oms.py`): limit orders capped a few points past each leg's touch (a cap, not the price paid; ADR 0016), cancels and reprices with twice the room each time, a one-leg order as a plain order, leg completion and margin checks (a refused one asked again for 3 s). An order the broker rejected fails its basket at once; a cancel left unconfirmed asks the venue where the order stands before it fails the basket. Nothing is sent at or after the session's close: an execution still running then ends with what filled, without a halt, and the strategy's stop fires again at the next open if it is still crossed. It knows nothing about strategies or instrument models.
_Avoid_: OMS (in prose), executor

**Ticket**:
One intent or rollover being executed: an id, a trigger price and an ordered list of baskets, executed one after the other.
_Avoid_: job, execution plan

**Basket**:
Legs that must end equally filled, sent as one multi-leg order, such as the two legs of a synthetic pair. A basket that opens a position is margin-checked first.
_Avoid_: combo, bundle

## Analytics

**Scenario**:
What a backtest runs on: the prices, and the costs and rollovers that go with them. One of `futures`, `spot` (30-minute bars), `spot-1m` (NIFTY spot in one-minute bars, as recorded) and `synthetic`.
_Avoid_: market, dataset

**Saved backtest**:
A completed backtest the analytics UI keeps under `reports/backtests/<id>/`, with its config, report, per-bar series and any Monte Carlo analysis. It can be renamed, annotated, re-run or deleted. The UI says "backtest", not "run", because a run means a live run.
_Avoid_: run, job (for the saved thing)

**Live monitor**:
The analytics UI's page for a PROD run (`live/monitor.py`), read from the run's logs and never written. It charts the series' candles for one session (today's forming as ticks arrive) or for all sessions together, with nights and weekends left out. On the chart: every level the strategy held (its observations, working orders and position), drawn over the time it held it; its fills at their prices; and the gaps.
_Avoid_: dashboard

**Gap**:
A minute or more of a session that the monitor's chart shades. *Stopped*: the run was not running (no clock in the input log). *Stale*: the run was up, but the series did not tick. *Paused*: the series ticked, but the engine had paused trading (its pause alerts, until it resumed or started again), so the strategy saw no ticks. Shorter outages are left out.

**Design kit**:
The shared styling in `ui/design/`: Sisyphus Research's dark and light themes (ADR 0018), component classes, fonts and the chart theme. The analytics UI and the exported HTML reports both use it, and no page defines colours of its own.
_Avoid_: theme (for the whole kit), stylesheet, component library
