# New positions on the roll day open in the next month

Decided on 24 Dec 2026 by the operator.

- **The problem:** a position opened on the roll day before 15:20 opened in the month that expires and was rolled within hours. In the chandelier backtest from October 2021 to December 2026 that is 31 of 62 roll days.
- **The rule:** on the roll day, no position opens in the month that expires. The series moves to the next month as soon as the run is flat, with no orders. A position from an earlier day keeps its contract until 15:20 and is rolled as before; if it exits sooner, the series moves then.
- **Until the series has moved, only exits may trigger.** A reversal closes in the old month and opens in the new one, as its exit and its entry are two orders.
- **Not before 09:20.** The roll gap moves every past bar, and it is taken from both months' quotes. On nine opens in December 2026 it was typically 8 points off in the first 15 seconds and 2 to 3 points after 5 minutes, and the next month's half spread fell from 8 points to 2.
- **A halted run keeps its rollover until 15:20,** so a run reset that day still moves.

**Cost:** a run that is flat at the open can't enter for 5 minutes, one day a month. Positions that open and close on the roll day trade the dearer month. The saving is small, about ₹700 to ₹1,100 a year for 1 lot; the gain is fewer positions going through a rollover.

**Still to do:** the backtest rolls at 15:20 whether or not it holds a position, so on roll days it can differ from a live run.
