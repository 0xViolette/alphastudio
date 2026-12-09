# Live run directory and event log (version 4)

A live run lives in `runs/<venue>/<strategy>/<started-at>/`, which is never
renamed. It holds `strategy.exe`, the run's own copy of the strategy
executable that started it, which it runs, so the build that started a run is
the one that resumes it; `hangup.log`, what the run wrote after its terminal
closed, if it did; and up to three logs. All are NDJSON, written by Python
(`live/runs.py`, `live/shell.py`).

- **`inputs.ndjson`**, the input log: every event the engine received, in
  order, with the clock events. The engine (`live/engine.py`) and the strategy
  are a function of it, so it is enough to replay a run for debugging. One
  event per line: `{"event": <name>, ...its fields}`, the name one of
  `Quote`, `Index`, `OrderUpdate`, `PlaceFailed`, `Margin`, `Positions`,
  `VenueStatus`, `HistoryReply`, `Clock`.
- **`events.ndjson`**, the event log: a header, then one line per thing the
  run did. Only ever appended to. A resume rebuilds the engine from its facts;
  every view (`uv run live report`, `runs/bars.csv`, `runs/activity.csv`, the
  wizard) reads it through `live/runs.py`.
- **`shadow.ndjson`**, the shadow backtest: written after the run, never by
  it (`uv run live paper` on stop, `uv run live report` before it reports).
  The logged bars and rollovers are streamed to `<strategy> shadow`
  (protocol/strategy.md): the strategy's backtest with no costs,
  back-adjusted. One line per bar stepped after the warmup:
  `{"t": <bar end>, "shadow": <record>}`.

Earlier versions are not read: `runs.find` lists only version 4 runs.

## Encoding

One codec, `live/codec.py`, for every value: a dataclass is an object of its
fields, a tuple a list, a side `"buy"` or `"sell"`, a mapping a list of
`[key, value]` pairs. An instrument is `{"expiry", "strike", "right"}`
(`right` is `"CE"` or `"PE"`), a pair `{"expiry", "strike"}`. Times are unix
seconds; expiries are `YYYYMMDD`.

A **record** (what one step of the strategy produced, protocol/strategy.md's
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
| `Reconnect` | : market data stale in session for 30 s; the feed connects again |
| `Alert` | `text`: the operator was notified |
| `Info` | `text`: a console note (warmup done, …) |

## Resume

`engine.restore` folds the facts into the engine: the bars' end, the held
pair and units, the front month after rollovers, and any halt; and from the
logged `Place` and `CheckMargin` ids (`e<basket>.<n>`), the last basket
number, so the resumed run's order ids are new.
`engine.conversation` replays the strategy conversation into a new strategy
process: every `Stepped` bar, each `Triggered` tick with its `Executed`, and
each `Rolled` with its `RollFilled` as a `Roll`. Every reply must equal the
logged one, or the resume is refused. An intent or a rollover without its
end fact (the run stopped in the middle of it) is left out of both:
reconciliation then finds what the venue holds, and a rollover is due again.
A refused fresh start leaves no directory behind.
