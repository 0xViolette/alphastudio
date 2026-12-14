"""The OCaml indicators against Python's own calculation of them."""

import unittest

from analytics.diagnostics import N_BARS, check_signals, observed, problems, random_bars, reference


class SignalsTest(unittest.TestCase):
    def test_ocaml_and_python_agree(self):
        self.assertEqual({name: found for name, found in check_signals().items() if found}, {})

    def test_every_signal_has_values_to_compare(self):
        for name, column in observed(random_bars()).items():
            self.assertGreater(sum(value is not None for value in column), N_BARS / 2, name)

    def test_a_different_number_is_found(self):
        column = reference(random_bars())["atr"]
        wrong = [*column[:-1], column[-1] * 1.001]
        self.assertEqual(len(problems("atr", column, wrong)), 1)
        self.assertEqual(len(problems("atr", column, [0.0, *column[1:]])), 1)  # pending against a value


if __name__ == "__main__":
    unittest.main()
