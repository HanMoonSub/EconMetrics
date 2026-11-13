import unittest
from unittest.mock import patch

import pandas as pd

import cheongju_public_candidate_20261112 as pc


class PublicCandidateTests(unittest.TestCase):
    def test_no_restricted_location_inputs(self):
        used = {c for _, cols, *_ in [*pc.COMPONENTS.values(), pc.BASELINE] for c in cols}
        self.assertFalse(used & pc.RESTRICTED)
        self.assertIn('loc_bus_count_500m', pc.RESTRICTED)
        self.assertIn('latitude', pc.RESTRICTED)

    def test_decision_rule(self):
        def res(n, c, b):
            return {'in_scope_rows': n, 'models': {'candidate': {'mape': c[0], 'within10': c[1]},
                                                   'baseline_rf': {'mape': b[0], 'within10': b[1]}}}
        self.assertEqual(pc.decide(res(149, (0.01, 1), (0.1, 0.5))), 'insufficient')
        self.assertEqual(pc.decide(res(500, (0.05, 0.85), (0.06, 0.80))), 'candidate_holds')
        self.assertEqual(pc.decide(res(500, (0.05, 0.79), (0.06, 0.80))), 'baseline_better')

    def test_october_commands_refuse_before_open(self):
        for opens, day in [(pc.PROVISIONAL_OPEN, '2026-11-22'), (pc.OCTOBER_OPEN, '2026-11-29')]:
            with patch.object(pc, 'today', return_value=pd.Timestamp(day)), \
                    patch.object(pc, 'check_plan', return_value={}), \
                    patch.object(pc, 'query_rows') as query:
                with self.assertRaises(SystemExit):
                    pc.run_october('/nonexistent', opens, 'x_access.json', 'x.json', True)
                query.assert_not_called()


if __name__ == '__main__':
    unittest.main()
