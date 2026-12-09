"""`uv run live` with no arguments: asks what to do and returns the command line
(printed, so it can be typed next time)."""

from __future__ import annotations

from datetime import datetime

import questionary

from analytics.backtest import available_strategies
from live import runs, workflows

ACTIONS = ("paper", "report", "reset")
DEFAULT_CAPITAL = 3_000_000


def choose(label: str, choices, default: str | None = None) -> str:
    return questionary.select(label, list(choices), default=default).unsafe_ask()


def rupees(text: str) -> float:
    return float(text.replace(",", ""))


def valid_capital(text: str) -> bool | str:
    try:
        return rupees(text) > 0 or "Enter a positive amount"
    except ValueError:
        return "Enter a positive amount, e.g. 5000000 or 5,000,000"


def ask_capital() -> list[str]:
    capital = int(rupees(questionary.text("Initial capital in ₹", default=f"{DEFAULT_CAPITAL:,}",
                                          validate=valid_capital).unsafe_ask()))
    return [] if capital == DEFAULT_CAPITAL else ["--capital", str(capital)]


def ask_paper(strategy: str) -> list[str]:
    """Resume the strategy's latest run, or start a new one. A run whose last bar is
    from an earlier day defaults to a fresh start: UAT clears positions overnight."""
    run = workflows.resumable(strategy, workflows.build(strategy))
    if run is None:
        return ask_capital()
    status = run.status()
    day = runs.format_ist(status.last_bar, "%Y-%m-%d") or run.path.name[:10]
    today = datetime.now(runs.IST).strftime("%Y-%m-%d")
    halted = f", halted: {status.halted}" if status.halted else ""
    label = (f"{run.name} (last bar {runs.format_ist(status.last_bar, '%d %b %H:%M') or 'none'}, "
             f"{status.lots:g} lots{halted})")
    if choose(label, ["resume", "fresh"], "resume" if day == today else "fresh") == "resume":
        return []
    return ["--fresh", *ask_capital()]


def pick_run(label: str) -> str:
    found = runs.find()[-9:]
    if not found:
        raise SystemExit("no runs yet")
    names = [r.name for r in found]
    return str(runs.RUNS / choose(label, names, names[-1]))


def wizard() -> list[str] | None:
    action = choose("Action", ACTIONS, "paper")
    match action:
        case "report":
            argv = ["report", pick_run("Run")]
        case _:
            strategies = available_strategies()
            last = runs.latest()
            strategy = choose("Strategy", strategies, last.strategy if last and last.strategy in strategies else None)
            argv = [action, "--strategy", strategy]
            if action == "paper":
                argv += ask_paper(strategy)
    print(f"\n  uv run live {' '.join(argv)}")
    return argv if questionary.confirm("Go?", default=True).unsafe_ask() else None
