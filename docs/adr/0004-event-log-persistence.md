# Engine state is rebuilt by replaying an event log

The engine persists an append-only event log of every signal bar stepped and every fill received, and restores state on restart by replaying it through a fresh strategy graph and ledger. We rejected serialising the compiled graph's memory because it holds closures in untyped arrays and is invalidated by any recompile of the strategy. A strategy binary that differs from the one that wrote the log is detected and needs explicit acceptance (superseded by ADR 0010: a different build means a fresh start, allowed only when flat).
