import unittest
from pathlib import Path
from unittest.mock import patch

import pandas as pd

import cheongju_provisional_october_20261112 as prov


def result(n, cand, base):
    return {'in_scope_rows': n, 'models': {'candidate': {'mape': cand[0], 'within10': cand[1]},
                                           'baseline_rf': {'mape': base[0], 'within10': base[1]}}}


class ProvisionalOctoberTests(unittest.TestCase):
    def test_decision_rule(self):
        self.assertEqual(prov.decide(result(149, (0.01, 0.99), (0.2, 0.1))), 'insufficient')
        self.assertEqual(prov.decide(result(150, (0.05, 0.82), (0.06, 0.80))), 'use_candidate_for_presentation')
        self.assertEqual(prov.decide(result(150, (0.05, 0.80), (0.05, 0.80))), 'use_candidate_for_presentation')
        self.assertEqual(prov.decide(result(500, (0.05, 0.79), (0.06, 0.80))), 'keep_current_style_model')
        self.assertEqual(prov.decide(result(500, (0.07, 0.85), (0.06, 0.80))), 'keep_current_style_model')

    def test_refuses_before_open_date_without_reading_targets(self):
        with patch.object(prov, 'today', return_value=pd.Timestamp('2026-11-22')), \
                patch.object(prov, 'check_plan', return_value={}), \
                patch.object(prov.base, 'query_rows') as query:
            for cmd in (prov.cmd_run, prov.cmd_collect):
                with self.assertRaises(SystemExit):
                    cmd(type('A', (), {'trades_dir': Path('/nonexistent')})())
            query.assert_not_called()
        self.assertFalse(prov.ACCESS.exists())

    def test_open_on_23rd(self):
        with patch.object(prov, 'today', return_value=pd.Timestamp('2026-11-23')):
            prov.require_open()

    def test_separate_access_file_keeps_final_evaluation_available(self):
        self.assertNotEqual(prov.ACCESS.name, 'october_access.json')
        self.assertEqual(prov.ACCESS.parent, prov.base.REPORT)


if __name__ == '__main__':
    unittest.main()
