"""The market data layer: instruments, the calendar, quotes, bars, fees, and
the instrument model that maps a strategy's one price series onto real
contracts. Pure values and functions: no I/O (except `fees.load`), no threads,
no clock, and nothing from `live/`."""
