# The shadow backtest is computed from the log, not inside the engine

Amended by ADR 0014: `<strategy>.exe shadow` reads a stream Python sends, and the log is Python's tagged JSON. Amended by ADR 0019: the shadow is worked out when a report first needs it, by the build that ran the run, and kept in the cache.

Supersedes the shadow part of ADR 0012. The engine used to carry a second simulation, a backtest stepped with every bar and roll, and wrote its fills into each bar record. Nothing it computed affected trading, yet an exception in it would have stopped a run that holds real positions, and the live process paid for a simulation only reports needed.

Now the event log records every bar and rollover, which is all the backtest needs, so `<strategy> live --shadow --dir RUN` replays them through the strategy's backtest (`RheoLive.Shadow`) and writes `shadow.ndjson` beside the log. `uv run live paper` does it on stop and `uv run live report` before it reports. The parity test compares live decisions with the same `Shadow.replay`.

The cost is that a run's shadow exists only after a run (or a report) has computed it, and it is the current build's strategy over the logged bars, so a report on a run from older code compares against today's strategy. Views of a run's own decisions still never re-run the strategy: they read the log.

The same change moved the log and wire to the JSON derived from the OCaml types (`ppx_yojson_conv`): a variant is a list, its name then its payload. Writing both directions of every type by hand had grown to about 570 lines (`wire.ml`, `event_log.ml`, `config.ml`), with a third copy in the Python views. The format is less friendly to read, so the Python side keeps it in two places only: `live/wire.py` for the adapter and `live/runs.py` for the views.
