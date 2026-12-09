# Market data feed and execution venue are separate roles

Nubra delivers market data only in PROD, but paper orders must go to UAT, so a Nubra paper run needs a PROD client for prices and a UAT client for orders. The engine therefore treats the market data feed and the execution venue as independent roles that can be bound to different environments (or brokers), rather than assuming one broker connection does both.

## Consequences

Instrument identifiers are environment-specific: a contract resolved in the feed's environment must be re-resolved in the venue's environment before an order is placed.

One adapter process may serve both roles (e.g. PROD feed and UAT venue). The Nubra SDK keeps auth state on the `InitNubraSdk` class (`HEADERS`, `BEARER_TOKEN`, `FLAG`) and in a fixed `auth_data.db`, so a second client in the same process silently skips login and reuses the first one's token. Each environment therefore gets its own SDK subclass with its own class-level auth state and token store.
