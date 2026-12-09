# The engine owns warmup and backfill through history requests

Superseded by ADR 0014: the same mechanism now lives in Python (`market/history.py`, driven by `live/engine.py`).

Reinforces ADR 0001.

Warmup (a fresh run's last sessions of bars) and backfill (the bars a resumed run missed) are one mechanism in the engine: it sends `fetch_history` for the index over the window, works out the ATM legs each minute needs (both months near a rollover), asks for exactly those, and builds back-adjusted bars by the same rules as live bars (`RheoLive.History`). The broker adapter only answers with minute closes.

Previously a Python copy of the bar, ATM, calendar and back-adjustment rules built warmup files, which the engine then read. Two copies of the rules can drift, and the copy that drifts decides the strategy's first live bars. Trading-calendar facts are kept to the minimum: expiries come from the broker's instrument master, and holidays are inferred from which days history has. There is no holiday file.

Every history reply is in the input log, so a replay rebuilds the same warmup without the broker.
