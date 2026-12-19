"""Does a score sort shares at all? Returns of the five fifths of the members, before costs."""

from __future__ import annotations

import numpy as np

from research.equities.facts import Facts


def groups(score: np.ndarray, member: np.ndarray, count: int = 5) -> tuple[np.ndarray, np.ndarray]:
    """The members with a score, and their share in each of [count] equal groups, the lowest scores first."""
    names = np.flatnonzero(member & np.isfinite(score))
    place = np.argsort(np.argsort(score[names], kind="stable"), kind="stable") * count // max(len(names), 1)
    share = (place[:, None] == np.arange(count)).astype(np.float32)
    return names, share / np.maximum(share.sum(0), 1)


def fifths(facts: Facts, member: np.ndarray, score: np.ndarray, every: int = 21, starts: int = 4, delay: int = 1,
           count: int = 5) -> np.ndarray:
    """D x 5: daily return of holding each fifth in equal parts, bought at the average price [delay] sessions after
    the score and changed [every] sessions; the average over [starts] start days."""
    panel, days = facts.panel, len(facts.panel.days)
    begin = int((member & np.isfinite(score)).any(1).argmax())
    total = np.zeros((days, count))
    for k in range(starts):
        daily = np.ones((days, count))
        turns = sorted({begin, *range(begin + k * every // starts, days - delay, every)})
        for t, following in zip(turns, [*turns[1:], days - delay]):
            d, until = t + delay, following + delay
            names, share = groups(score[t], member[t], count)
            path = (1 + panel.after[d, names]) * facts.growth[d:until, names] / facts.growth[d, names]
            value = path @ share
            daily[d] *= value[0]
            daily[d + 1:until] = value[1:] / value[:-1]
            if until < days:  # held until the average price of the next change
                daily[until] = path[-1] * (1 + panel.to_trade[until, names]) @ share / value[-1]
        total += daily - 1
    return total / starts


def decay(facts: Facts, member: np.ndarray, score: np.ndarray, reach: int = 252, step: int = 5) -> np.ndarray:
    """Average return of the best fifth above the worst after 1 to [reach] sessions, over scores [step] apart."""
    begin = int((member & np.isfinite(score)).any(1).argmax())
    total, seen = np.zeros(reach), np.zeros(reach)
    for t in range(begin, len(facts.panel.days) - 1, step):
        names, share = groups(score[t], member[t])
        end = min(t + 1 + reach, len(facts.panel.days))
        path = (1 + facts.panel.after[t + 1, names]) * facts.growth[t + 1:end, names] / facts.growth[t + 1, names] @ share
        total[:len(path)] += path[:, -1] - path[:, 0]
        seen[:len(path)] += 1
    return total / seen
