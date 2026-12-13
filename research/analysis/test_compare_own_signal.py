"""A rollover in the futures comparison, on the PROD run's own data: a made-up one into the same contract 100
points higher must trade exactly as no rollover does, apart from the two roll fills.

    uv run python -m unittest research.analysis.test_compare_own_signal"""

import unittest
from dataclasses import replace
from datetime import date, datetime
from pathlib import Path

from live.runs import Run
from research.analysis import compare_own_signal as compare

RUN = Run(Path(__file__).resolve().parents[2] / "runs" / "prod" / "chandelier" / "2026-12-10-113747")
GAP, LOT = 100.0, 65
DAYS = [date(2026, 12, d) for d in (10, 11, 14, 15, 16, 17)]
ROLLED = datetime(2026, 12, 14, 15, 20, tzinfo=compare.IST).timestamp()  # a short is open, from 12:00


def higher(tick):
    return replace(tick, price=tick.price + GAP, sell=tick.sell + GAP, buy=tick.buy + GAP, harsh=None)


def moved(bar):
    return bar.shift(GAP)


@unittest.skipUnless(RUN.events_file.exists(), "needs the December PROD run")
class RollTest(unittest.TestCase):
    def test_a_rollover_changes_nothing_but_its_own_two_fills(self):
        warmup = []
        for path in sorted((compare.FUTURES / "1m").glob("*.parquet")):
            if date.fromisoformat(path.stem) < DAYS[0]:
                rows = compare.pl.read_parquet(path).sort("time")
                warmup += compare.bars_of(rows) if rows.height else []
        plain, rolled = [], []
        for day in DAYS:
            bars, ticks = compare.contract_day(day, LOT, "20261229")
            plain.append((bars, ticks, None))
            if day < date(2026, 12, 14):
                rolled.append((bars, ticks, None))
            elif day > date(2026, 12, 14):
                rolled.append(([moved(bar) for bar in bars], [higher(tick) for tick in ticks], None))
            else:
                out = [tick for tick in ticks if tick.time <= ROLLED][-1]
                roll = compare.Roll(ROLLED, out, higher(out))
                rolled.append((*compare.spliced(bars, ticks, [higher(tick) for tick in ticks], roll), roll))
        want, _ = compare.simulate(RUN, warmup, plain, [])
        got, record = compare.simulate(RUN, warmup, rolled, [])
        rolls = [trade for trade in got if trade.id.startswith("roll")]
        self.assertEqual([(trade.id, trade.side.value) for trade in rolls], [("roll out", "buy"), ("roll in", "sell")])
        self.assertAlmostEqual(rolls[1].price - rolls[0].price, GAP)
        after = lambda trade: GAP if trade.time > ROLLED else 0.0
        self.assertEqual([(t.time, t.id, round(t.price - after(t), 2), round(t.trigger - after(t), 2))
                          for t in got if t not in rolls],
                         [(t.time, t.id, round(t.price, 2), round(t.trigger, 2)) for t in want])
        gross = lambda trades: sum(-t.side.sign * t.price * LOT for t in trades)
        self.assertEqual(len(want) % 2, 0)
        self.assertAlmostEqual(gross(got), gross(want), places=2)


if __name__ == "__main__":
    unittest.main()
