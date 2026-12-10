# Live run directory, what it received and event log (version 4)

A live run lives in `runs/<venue>/<strategy>/<started-at>/`, which is never
renamed. It holds `strategy.exe`, the run's own copy of the strategy
executable that started it, which it runs, so the build that started a run is
the one that resumes it; `console.log`, everything the run told the operator;
`status.json`, how it was doing at its last look (live/status.py), restored from by nothing;
and two logs, NDJSON written by Python (`live/inputs.py`, `live/shell.py`):

- **`inputs.ndjson`**, the input log: every event the engine received, except
  the market data, which goes to the market store (below).
- **`events.ndjson`**, the event log: a header, then one line per thing the
  run did. Only ever appended to. A resume rebuilds the engine from its facts;
  every view (`uv run live report`, the live monitor, the wizard) reads it
  through `live/runs.py`.

What can be worked out from them again is kept in the cache instead
(`~/.cache/alphastudio/live/<venue>/<strategy>/<started-at>/`): the monitor's
finished sessions, and the shadow backtest, `shadow.ndjson`, which `uv run live
report` brings up to date by streaming the logged bars and rollovers to
`<strategy> shadow` (docs/protocol/strategy.md): the strategy's backtest with no
costs, back-adjusted, one line per bar stepped after the warmup,
`{"t": <bar end>, "shadow": <record>}`.

Earlier versions are not read: `runs.find` lists only version 4 runs.

## What the engine received

The engine (`live/engine.py`) and the strategy are a function of the events the
engine received, so those are enough to replay a run for debugging.
`inputs.events(run)` (`live/inputs.py`) gives them all, in order. They are kept
in three places:

- **The live tape** (`live/tape.py`): every `Index` tick and option `Quote`, one
  file a day for whichever run received them,
  `data/market/nse/nifty/tape/<day>.ndjson` while it is recorded (a line
  `{"from": <row>}`, then a line a row), `<day>.parquet` once the run stops. One
  run records at a time: a PROD run always, a UAT run only while no PROD run is
  up.
- **The market store**: what each `HistoryReply` fetched, one Parquet file a
  fetch, in `data/market/nse/nifty-closes/1m/` and
  `data/market/nse/nifty-options/1m/`.
- **`inputs.ndjson`**: everything else, one event per line, `{"event": <name>,
  ...its fields}`, the name one of `OrderUpdate`, `PlaceFailed`, `Margin`,
  `Positions`, `VenueStatus`, `HistoryReply`, `Clock`. While the run records the
  tape, each line ends with `"tape": <row>`, how many of the day's rows came
  before it, and a fetched `HistoryReply` has `"fetch": <its file in the store>`
  in place of its candles. A line `{"tape": <day>, "from": <row>}` says the run
  began to record that day's tape there, and `{"tape": <day>, "to": <row>}` that
  it stopped.

When recording fails, the operator hears of it and the run goes on; the rest of
that day's ticks are then missing here. UAT runs from before 9 December 2026
keep their ticks in `inputs.ndjson` itself, which `inputs.Reader` reads too.

## Encoding

One codec, `live/codec.py`, for every value: a dataclass is an object of its
fields, a tuple a list, a side `"buy"` or `"sell"`, a mapping a list of
`[key, value]` pairs. An instrument is `{"expiry", "strike", "right"}`
(`right` is `"CE"` or `"PE"`), a pair `{"expiry", "strike"}`. Times are unix
seconds; expiries are `YYYYMMDD`.

A **record** (what one step of the strategy produced, docs/protocol/strategy.md's
`bar_record` decoded once by `live/protocol.py`):
`{bar: {timestamp, open, high, low, close}, fills, orders, new_orders,
observations: [[name, value or null]], roll_gap, ledger: {lots, cash, realised,
entry, avg_entry}}`, where `timestamp` is the bar's end, a fill is
`{id, side, price, trigger_price, lots, fees}`, and an order
`{id, action: [name, target or null], kind: [name, price or null]}`.

## Header

```json
{"strategy":"chandelier","build":"<md5 of the executable>","venue":"uat","front":"20261229","next":"20270126","config":{…},"version":4}
```

`build` is the digest of the strategy executable that started the run; the
run resumes only on that build: a UAT run when it is the one built now, a
PROD run from its `strategy.exe`. `config` is the run's `live.engine.Config`,
frozen at the start with the broker's lot size and tick: `capital`,
`lot_size`, `tick`, `model {strike_step, width}`, `bars {seconds, session
{opens, closes} or null, grace}`, `rolls {sessions_before, time_of_day}`,
`warmup_sessions`, `stale_after`, `execution {room, timeout,
max_reprices, max_completions, margin_wait}`, and the fee `rates`. A field a
header lacks takes its default.

## Lines

After the header, each line is `{"at": <engine time>, "fact": <name>, ...its
fields}`.

**Facts**, which a resume rebuilds the engine from (`live/facts.py`):

| Fact | Fields | Written |
|---|---|---|
| `Stepped` | `kind` (`"warmup"`, `"backfill"` or `"live"`), `record` | the strategy stepped a bar |
| `Triggered` | `tick {price, exits_only}`, `intent {id, side, lots, trigger_price}` | a tick offered to the strategy triggered a working order |
| `Executed` | `id`, `fills`, `pairs` (the pair each fill traded), `held` (pair or null), `units` (signed) | the intent's execution ended; the position after it |
| `RollPlanned` | `expiry`, `time` | the operator said when the rollover to `expiry` is, from 7 days before it (ADR 0020) |
| `SessionChanged` | `session {opens, closes, f_and_o: [[from day, close], ...]}` | the market's hours changed under the run and hold from here on (F&O to 15:40 from 3 Aug 2026, to 15:45 from 7 Dec); written once at a resume |
| `Rolled` | `expiry`, `exit_price`, `entry_price` | a rollover to `expiry` began; the gap is `entry_price − exit_price` |
| `RollFilled` | `fills`, `pairs`, `held`, `units` | that rollover ended: its squareoff and re-entry |
| `OrderClosed` | `update {id, fills: [{instrument, filled, avg_price}], closed, rejected, broker_id, status, reason, received_at, sent_at, filled_at}` | the venue closed an order (`rejected`: the broker refused it); the last three are the broker's clock, for latency |
| `Halted` | `reason` | trading halted |
| `Reset` | | the operator cleared a halt (`uv run live reset`) |

**For readers**: every command the run gave, and every alert and note.

| Line | Fields |
|---|---|
| `Place` | `id`, `legs: [{instrument, side, qty, limit}]` |
| `Cancel` | `id` |
| `CheckMargin` | `id`, `legs` (asked again with the same `id` while refused, for `margin_wait`) |
| `RequestOrder` | `id`: where the order stands, asked when its cancel went unconfirmed; the answer is an `OrderUpdate` |
| `RequestPositions` | |
| `Subscribe` | `instruments` |
| `FetchHistory` | `request {id, since, until, instruments or null}` |
| `Reconnect` | : market data stale in session, as the operator hears of it and every 30 s after; the feed connects again |
| `ReconnectVenue` | : order updates down in session for 30 s, and every 30 s after; the venue connects them again |
| `Alert` | `text`: the operator was notified |
| `Info` | `text`: a console note (warmup done, …) |

## Resume

`engine.restore` folds the facts into the engine: the bars' end, the held
pair and units, the front month after rollovers, the roll day the operator gave, and any halt; and from the
logged `Place` and `CheckMargin` ids (`e<basket>.<n>`), the last basket
number, so the resumed run's order ids are new.
`engine.conversation` replays the strategy conversation into a new strategy
process: every `Stepped` bar, each `Triggered` tick with its `Executed`, and
each `Rolled` with its `RollFilled` as a `Roll`. Every reply must equal the
logged one, or the resume is refused. An intent or a rollover without its
end fact (the run stopped in the middle of it) is left out of both:
reconciliation then finds what the venue holds, and a rollover is due again.
A refused fresh start leaves no directory behind.
