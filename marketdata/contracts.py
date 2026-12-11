"""What a series of minutes is of: a contract by what it is, never by a broker's name for it."""

from __future__ import annotations

from typing import NamedTuple


class Contract(NamedTuple):
    """A future or an option, or a share or an index, which have no expiry. Its market is the folder it is in."""
    underlying: str
    expiry: str | None = None  # YYYYMMDD
    strike: int | None = None  # paise
    right: str | None = None  # "CE" (call) or "PE" (put)

    def __str__(self) -> str:
        strike = None if self.strike is None else f"{self.strike / 100:g}"
        return " ".join(str(part) for part in (self.underlying, self.expiry, strike, self.right) if part is not None)


def parse(text: str) -> Contract:
    """The contract that is written as [text]."""
    underlying, expiry, strike, right = (*text.split(" "), None, None, None)[:4]
    return Contract(underlying, expiry, None if strike is None else round(float(strike) * 100), right)


MONTHS = "123456789OND"  # a month in a weekly name


def symbol(contract: Contract, monthly: bool) -> str:
    """The exchange's name for a future or an option, which Fyers and Nubra use too. [monthly]: its expiry is the last
    of its month, and is named by the month alone, as in NIFTY26DEC25400CE; a weekly one is NIFTY26D2425400CE."""
    year, month, day = contract.expiry[2:4], int(contract.expiry[4:6]), contract.expiry[6:]
    expiry = f"{year}{abbreviation(month)}" if monthly else f"{year}{MONTHS[month - 1]}{day}"
    end = "FUT" if contract.right is None else f"{contract.strike / 100:g}{contract.right}"
    return f"{contract.underlying}{expiry}{end}"


def abbreviation(month: int) -> str:
    return ("JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT", "NOV", "DEC")[month - 1]
