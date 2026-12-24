# Views read the event log, which records a shadow backtest (shadow superseded by ADR 0013)

Amended by ADR 0014: the views read event log version 4, Python's own tagged JSON. Amended by ADR 0019: `runs/bars.csv` and `runs/activity.csv` are gone, and the live monitor is a view too.

Every view of a live run (the run report, `runs/bars.csv` and `runs/activity.csv`, and the wizard's run status) is a Python function of the run's event log. None of them re-runs the strategy. So at each bar close the engine writes down what the strategy decided: the working orders it installed, its observed values, the ledger, and the fills and ledger of a shadow backtest (`RheoTrading.Backtest`, no costs, back-adjusted) stepped with the same bars and roll gaps.

We rejected recomputing views from bars by re-running the strategy (the old `export` and `report` paths). Their answers depend on the build that happens to be present, they need the build that traded the run, and they cost a run of the strategy for every look.

Live-versus-backtest parity becomes a comparison inside one log: per bar, the live fills' decisions (order id, side, trigger and lots) against the shadow's. `uv run live replay RUN` feeds a run's input log through any strategy on the simulated venue and prints that comparison, replacing the separate parity command. (The replay command was removed on 2026-12-04: the parity test in `rheoverse/rheo-live/test` drives the engine against the simulated venue and compares the same decisions.)
