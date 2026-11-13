import unittest

import numpy as np

from ratio_study_20261112 import coverage, interval_quantiles, ratio_study


class RatioStudyTests(unittest.TestCase):
    def test_perfect_predictions(self):
        sale = np.array([10000, 20000, 30000, 40000.0])
        s = ratio_study(sale, sale)
        self.assertEqual((s['median_ratio'], s['cod'], s['prd']), (1.0, 0.0, 1.0))
        self.assertAlmostEqual(s['prb'], 0.0)

    def test_regressive_predictions_show_up(self):
        sale = np.linspace(10000, 50000, 50)
        pred = 0.5 * sale + 15000  # overvalues cheap, undervalues expensive
        s = ratio_study(pred, sale)
        self.assertGreater(s['prd'], 1.03)
        self.assertLess(s['prb'], -0.05)

    def test_known_cod(self):
        sale = np.ones(4) * 100
        s = ratio_study(np.array([90, 110, 90, 110.0]), sale)
        self.assertAlmostEqual(s['cod'], 10.0)

    def test_interval_coverage_in_sample(self):
        rng = np.random.default_rng(0)
        pred = np.full(10000, 30000.0)
        sale = pred * np.exp(rng.normal(0, 0.06, 10000))
        q = interval_quantiles(pred, sale)
        c = coverage(pred, sale, q)
        self.assertAlmostEqual(c['80'], 0.80, places=2)
        self.assertAlmostEqual(c['90'], 0.90, places=2)


if __name__ == '__main__':
    unittest.main()
