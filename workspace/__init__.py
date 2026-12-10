"""The repository: where things are, the strategies in it, and building one."""

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
STRATEGIES = ROOT / "strategies"
MARKET = ROOT / "data" / "market"  # <market>/<instrument>/<resolution>/, each with its source.json
COSTS_SCHEMA = ROOT / "rheoverse" / "rheo-backtest" / "costs_schema.json"


class BuildFailed(Exception):
    """dune could not build a strategy."""


def strategies() -> list[str]:
    """The strategies in strategies/, by name."""
    return [path.stem for path in sorted(STRATEGIES.glob("*.ml"))]


def build(strategy: str) -> Path:
    """The strategy's executable, built now if its sources changed."""
    target = f"strategies/{strategy}.exe"
    process = subprocess.run(["dune", "build", target], cwd=ROOT, capture_output=True, text=True)
    if process.returncode:
        raise BuildFailed(f"building {strategy} failed:\n{process.stderr.strip()}")
    return ROOT / "_build" / "default" / target
