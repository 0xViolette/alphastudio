# The engine triggers orders; nothing rests at the broker

The engine evaluates working stop/market orders against each incoming tick, treating the tick as a bar with open = high = low = close and reusing `rheo-trading`'s `Broker` fill rules, then asks the execution venue to execute immediately. We do not place resting trigger orders (e.g. Nubra `entryConfig` LTP triggers), even though they would survive an engine crash, because their trigger semantics would replace the backtest's and are not available at every broker.

## Consequences

If the engine is down, no stop protects an open position. Engine and feed liveness therefore become safety concerns, not just availability ones.
