"""Eleven sectors from the exchange's changing industry names, and a guess for companies that never had one."""

from __future__ import annotations

import numpy as np
import polars as pl

SECTORS = {  # words in the industry name; the first match wins
    "Financials": "FINANC|BANK", "Technology": "^IT$|COMPUTER|INFORMATION", "Health": "PHARMA|HEALTH",
    "Chemicals": "CHEMICAL|FERTILI|PESTICIDE|DYES", "Autos": "AUTO|TYRE|CYCLE",
    "Construction": "CEMENT|CONSTRUCTION|REALTY",
    "Materials": "METAL|STEEL|MINING|ALUMIN|PAPER|PACKAG|PLASTIC|FOREST|REFRACT|ABRASIVE|ELECTRODES|CASTING",
    "Energy": "ENERGY|POWER|OIL|GAS|REFINER",
    "Consumer": "CONSUMER GOODS|CONSUMER DURABLE|MOVING CONSUMER|TEXTILE|SUGAR|TEA |FOOD|CIGAR|BREW|PERSONAL|DETERG"
                "|SOLVENT|GEMS|LEATHER|PAINTS|AIRCOND",
    "Services": "SERVICE|MEDIA|TELECOM|HOTEL|TRAD|TRAVEL|SHIPPING|PRINTING", "Industrials": ""}
NAMES = list(SECTORS)
FIRST = 252  # sessions


def sector_of(industry: pl.Expr) -> pl.Expr:
    name = industry.str.strip_chars().str.to_uppercase()
    found = pl.when(name.is_null()).then(None)
    for index, words in enumerate(SECTORS.values()):
        found = found.when(name.str.contains(words)).then(pl.lit(index))
    return found.otherwise(None).cast(pl.Int8)


def labels(lists: pl.DataFrame, symbols: pl.DataFrame, keys: list[str]) -> np.ndarray:
    """Each company's usual sector in the archived index [lists], -1 if it was in none; [symbols] pairs every symbol
    ever used with its company's key."""
    found = (lists.with_columns(sector=sector_of(pl.col("industry"))).drop_nulls("sector").join(symbols, on="symbol")
             .group_by("key").agg(pl.col("sector").mode().min()))
    known = dict(found.iter_rows())
    return np.array([known.get(key, -1) for key in keys], np.int8)


def filled(label: np.ndarray, returns: np.ndarray, traded: np.ndarray, first: np.ndarray, last: np.ndarray) -> np.ndarray:
    """[label] with each blank filled by the sector whose members the share's own moves follow most closely in its
    first [FIRST] sessions, all of them before it can be bought."""
    moves = np.where(traded, np.clip(returns, -0.2, 0.2), 0)
    sector = np.stack([moves[:, label == s].sum(1) / np.maximum(traded[:, label == s].sum(1), 1)
                       for s in range(len(NAMES))], axis=1)
    whole = sector.mean(1)
    own = sector - whole[:, None]
    out = label.copy()
    for i in np.flatnonzero(label < 0):
        a, b = first[i], min(first[i] + FIRST, last[i] + 1)
        out[i] = np.argmax((moves[a:b, i] - whole[a:b]) @ own[a:b] / np.sqrt((own[a:b] ** 2).sum(0) + 1e-12))
    return out
