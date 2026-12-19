"""How families are joined and which periods count."""

import unittest

import numpy as np

from research.equities import evaluation


class ByRecord(unittest.TestCase):
    def test_equal_until_there_is_a_record_then_half_by_it(self):
        days = evaluation.LEARNING + 10
        noise = np.tile([0.01, -0.01], days)[:days]
        earned = np.stack([noise + 0.002, noise + 0.001])
        say = evaluation.by_record(earned)
        np.testing.assert_allclose(say.sum(0), 1)
        np.testing.assert_allclose(say[:, evaluation.LEARNING], 0.5)
        np.testing.assert_allclose(say[:, -1], [0.25 + 0.5 * 2 / 3, 0.25 + 0.5 / 3], atol=0.002)

    def test_today_does_not_count_for_today(self):
        earned = np.random.default_rng(1).normal(0, 0.01, (2, evaluation.LEARNING + 5))
        shock = earned.copy()
        shock[0, -1] = 5
        np.testing.assert_array_equal(evaluation.by_record(earned), evaluation.by_record(shock))

    def test_a_family_that_lost_counts_half_of_an_equal_part(self):
        noise = np.random.default_rng(1).normal(0, 0.01, (2, evaluation.LEARNING + 5))
        say = evaluation.by_record(noise - noise.mean(1, keepdims=True) + [[0.001], [-0.001]])
        np.testing.assert_allclose(say[:, -1], [0.75, 0.25])


class Names(unittest.TestCase):
    def test_a_mix_needs_accounts_if_one_part_does(self):
        self.assertTrue(evaluation.needs_accounts("Momentum + Quality, by record"))
        self.assertFalse(evaluation.needs_accounts("Momentum + low volatility"))
        self.assertTrue(evaluation.needs_accounts("book yield"))


if __name__ == "__main__":
    unittest.main()
