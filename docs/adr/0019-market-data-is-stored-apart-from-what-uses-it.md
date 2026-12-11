# Market data is stored apart from what uses it

Decided on 13 Dec 2026. Before, research history sat in CSV files under `data/raw/`, and each live run kept every tick it received in its own input log, 280 MB in two days, next to what the run itself did.

- **One market store,** `data/market/<market>/<instrument>/<resolution>/`, for history that was fetched and ticks that were recorded. Backtests and live runs both read it. Each dataset says in a `source.json` what it is and where it came from.
- **Raw data only.** The synthetic price, resampled bars and back-adjusted series are worked out by whatever needs them, so a changed rule can't leave stale files behind.
- **Parquet once finished, NDJSON while being recorded.** Parquet keeps floats and types exactly and is about a fifth of the CSV's size, but a file can't be appended to safely. So the live tape records lines, and becomes Parquet when the run stops.
- **The tape belongs to the day, not to the run.** One run records at a time, a PROD run before a UAT run. The run's input log keeps what is the run's own, its account's events and its clock, and says how many rows of the tape came before each. `inputs.Reader` puts them back in the order the engine received them, so a run can still be replayed exactly.
- **Recording never stops a run.** When it fails, the operator is told and the run trades on. A resume needs none of it: it reads only the event log and the pinned `strategy.exe`.
- **What can be worked out again is cached, not stored:** a run's shadow backtest and the monitor's finished sessions are in `~/.cache/alphastudio/live/`. `runs/bars.csv` and `runs/activity.csv` are gone; the run report and the monitor show the same from the event log.

**Considered**

- **A database** (DuckDB, SQLite): rejected. One process writes each file and everything reads whole days or whole datasets, which Parquet files do with nothing to run or migrate.
- **Every run recording its own ticks:** rejected. A UAT run next to a PROD run stored the same market twice.

**Cost:** a run's folder no longer stands alone. Replaying it needs the tapes of its days.
