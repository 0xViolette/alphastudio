"""The engine's decisions on fixed market data, against golden files.

The files were recorded from the differential check against the old OCaml engine (.scratch/live-boundary,
ticket 06), which made the same decisions on the same streams. Each holds a scenario's settings, its input
events, and every effect the engine had performed, in order. The streams:
- both strategies, with and without venue latency;
- orders that run out of reprices;
- a reversal;
- two rollovers, one with a position and one flat (moved to days of their own on 24 Dec 2026, ADR 0022);
- stale quotes and a venue outage;
- a warmup from history.

After an intended change of decisions, `uv run python -m live.test_golden --update` rewrites them."""

import gzip
import json
import sys
import unittest
from pathlib import Path

from live import codec, engine, runs
from live.engine import Config, Record
from live.simulated import SimulatedVenue, drive
from live.strategy import StrategyProcess
from live.test_engine import STRATEGIES
from market import calendar as cal

GOLDEN = Path(__file__).parent / "golden"


def load(path: Path) -> dict:
    return json.loads(gzip.decompress(path.read_bytes()))


def save(path: Path, scenario: dict) -> None:
    path.write_bytes(gzip.compress(json.dumps(scenario).encode(), mtime=0))


def decision(effect: engine.Effect) -> dict:
    value = effect.fact if isinstance(effect, Record) else effect
    return json.loads(json.dumps({"decision": type(value).__name__, **codec.dump(value)}))


def decide(scenario: dict) -> list[dict]:
    """Every effect, in order, of the scenario's events through the engine, the simulated venue and the
    strategy's serve process."""
    config = codec.load(Config, scenario["config"])
    state = engine.create(config, scenario["expiry"], codec.load(tuple[cal.Roll, ...], scenario["rolls"]))
    if scenario["fresh"] is not None:
        state = engine.start(state, fresh=scenario["fresh"])
    events = (runs.tagged(runs.EVENTS, "event", dict(row)) for row in scenario["inputs"])
    with StrategyProcess([STRATEGIES, scenario["strategy"], "serve"]) as process:
        process.call(engine.hello(config))
        _, _, effects = drive(state, events, SimulatedVenue(latency=scenario["latency"]), process.call)
    return [decision(effect) for effect in effects]


def first_difference(golden: list, new: list) -> str | None:
    for n, (a, b) in enumerate(zip(golden, new)):
        if a != b:
            return f"decision {n}:\n  golden {a}\n  new    {b}"
    if len(golden) != len(new):
        n = min(len(golden), len(new))
        return f"{len(golden)} golden decisions, {len(new)} new; from {n}: golden {golden[n:n + 2]} new {new[n:n + 2]}"
    return None


class GoldenTest(unittest.TestCase):
    def test_the_engine_decides_as_recorded(self):
        paths = sorted(GOLDEN.glob("*.json.gz"))
        self.assertTrue(paths)
        for path in paths:
            with self.subTest(path.name):
                scenario = load(path)
                if difference := first_difference(scenario["decisions"], decide(scenario)):
                    self.fail(difference)


def update() -> None:
    for path in sorted(GOLDEN.glob("*.json.gz")):
        scenario = load(path)
        save(path, {**scenario, "decisions": decide(scenario)})


if __name__ == "__main__":
    update() if sys.argv[1:] == ["--update"] else unittest.main()
