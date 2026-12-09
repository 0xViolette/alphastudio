(lang dune 3.24)

(name alphastudio)

; one local workspace; nothing here is published, so no opam files are generated

(package
 (name rheo)
 (synopsis "Synchronous dataflow DSL for trading strategies"))

(package
 (name rheo-ta)
 (synopsis "Technical indicators built from Rheo combinators"))

(package
 (name rheo-trading)
 (synopsis "Strategy surface, simulated broker, costs and the event loop shared by backtest and live runs"))

(package
 (name rheo-backtest)
 (synopsis "Offline runs: stdin decoding, CLI and CSV reports"))

(package
 (name rheo-live)
 (synopsis "The strategy process of a live run, and its shadow backtest"))
