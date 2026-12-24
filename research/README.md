# research

Everything that feeds or studies the strategies in `../strategies/`.

[Resume Chandelier ML v1](notes/Chandelier%20ML%20v1/summary.md) for the NIFTY 50 study that changes only Chandelier's trailing width. The handoff includes the frozen rules, results and next tests.

```
emitters/   write the binary stream a backtest reads, from ../data/market/
ingest/     fetch market data into ../data/market/: binance/ (futures bars), dhan/ (local-only)
analysis/   one-off studies of live runs
equities/   do ranked portfolios of NSE shares pay after costs; fetch, study, report
dual_momentum/  two videos on switching between stocks and gold, rebuilt and tested; fetch, study, report
partner_models/  48 partners for chandelier, from ranking models to an opening-range short; checks, report
notes/      written research, one folder per topic; start with its summary.md
```
