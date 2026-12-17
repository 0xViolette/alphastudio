"""The strategy protocol's codec against the golden transcript (docs/protocol/strategy.golden.ndjson), and the
strategy process: the same conversation with a real `serve` process, and how it ends."""

import json
import sys
import unittest
from pathlib import Path

from live import protocol
from live.strategy import StrategyDied, StrategyProcess
from live.test_engine import STRATEGIES

GOLDEN = Path(__file__).resolve().parent.parent / "docs/protocol/strategy.golden.ndjson"


def golden():
    return [json.loads(line) for line in GOLDEN.read_text().splitlines()]


class CodecTest(unittest.TestCase):
    def test_every_golden_input_encodes_back_to_itself(self):
        for case in golden():
            self.assertEqual(json.loads(protocol.encode(protocol.from_json(case["input"]))), case["input"])

    def test_every_golden_reply_decodes(self):
        replies = [protocol.decode(json.dumps(case["reply"])) for case in golden()]
        intents = [o for reply in replies for o in reply if isinstance(o, protocol.Intent)]
        self.assertTrue(intents)
        self.assertTrue(all(isinstance(o, (protocol.Stepped, protocol.Intent)) for reply in replies for o in reply))
        last = [o.record for reply in replies for o in reply if isinstance(o, protocol.Stepped)][-1]
        self.assertEqual((last.ledger.lots, last.ledger.entry), (2.0, 25261.0))

    def test_the_shadow_stream_leaves_out_a_rolls_fills(self):
        roll = protocol.Roll(25000.0, 25120.0, ())
        self.assertEqual(json.loads(protocol.encode(roll, shadow=True)),
                         ["Roll", {"exit_price": 25000.0, "entry_price": 25120.0}])
        self.assertEqual(json.loads(protocol.encode(roll))[1]["fills"], [])

    def test_what_isnt_the_protocol_is_refused(self):
        for line in ["not json", '{"Stepped": 1}', '[["Tick", {"price": 1.0}]]', '[["Hello", {"v": 1}]]',
                     '[["Nope", {}]]']:
            with self.assertRaises(protocol.ProtocolError, msg=line):
                protocol.decode(line)


class StrategyProcessTest(unittest.TestCase):
    def setUp(self):
        if not STRATEGIES.exists():
            self.skipTest(f"{STRATEGIES} is missing: run `dune build` first")

    def test_a_serve_process_replays_the_golden_transcript(self):
        with StrategyProcess([STRATEGIES, "golden", "serve"]) as process:
            for case in golden():
                self.assertEqual(process.call(protocol.from_json(case["input"])),
                                 protocol.decode(json.dumps(case["reply"])), case["input"])

    def test_it_exits_0_at_the_end_of_its_input(self):
        process = StrategyProcess([STRATEGIES, "golden", "serve"])
        process.call(protocol.Hello(65.0, 1e6))
        self.assertEqual(process.close(), 0)

    def test_a_broken_rule_ends_it_with_2(self):
        process = StrategyProcess([STRATEGIES, "golden", "serve"])
        with self.assertRaisesRegex(StrategyDied, "exited with 2"):
            process.call(protocol.Tick(25000.0, exits_only=False))  # before Hello
        process.close()

    def test_a_reply_that_isnt_the_protocol_ends_it(self):
        script = "import sys; sys.stdin.readline(); print('debug: hello', flush=True); sys.stdin.read()"
        process = StrategyProcess([sys.executable, "-c", script])
        with self.assertRaisesRegex(StrategyDied, "replied 'debug: hello'"):
            process.call(protocol.Hello(65.0, 1e6))
        self.assertNotEqual(process.close(), 0)


if __name__ == "__main__":
    unittest.main()
