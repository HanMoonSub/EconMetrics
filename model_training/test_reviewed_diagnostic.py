"""Temporal separation and paired arithmetic checks for retrospective diagnosis."""
import json
from pathlib import Path
import unittest

import numpy as np
import pandas as pd

from diagnose_reviewed_candidate import price_free_queries, summarize, paired_metrics
from frozen_candidate import feature_frame


class DiagnosticTests(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        self.protocol = json.loads((root / 'model_training/reviewed_candidate_plan_20261103.json').read_text())['model']
        self.training = pd.DataFrame([{'source_csv_row': str(i), 'contract_date': pd.Timestamp(day),
            'source_month': day[:7].replace('-', ''), 'aptSeq': 'synthetic', 'sggCd': '43113',
            'dong_code': '4311310000', 'public_road_code': '431130000001', 'area': 80.,
            'floor': 10, 'built_year': 2000, 'price_manwon': 10000. + i}
            for i, day in enumerate(['2026-06-01','2026-07-01','2026-08-01'])])
        self.targets = self.training.iloc[:1].copy()
        self.targets['source_csv_row'] = 'target'; self.targets['contract_date'] = pd.Timestamp('2026-09-01')
        self.targets['source_month'] = '202609'; self.targets['public_road_code'] = '431130000999'

    def test_target_price_and_target_road_code_never_enter_queries(self):
        before = price_free_queries(self.training, self.targets, self.protocol, 'contract_lag')
        self.targets['price_manwon'] = 999999.; self.targets['public_road_code'] = '431130000777'
        after = price_free_queries(self.training, self.targets, self.protocol, 'contract_lag')
        pd.testing.assert_frame_equal(before, after)
        self.assertNotIn('price_manwon', after)
        self.assertEqual(after.iloc[0].public_road_code, '431130000001')

    def test_september_training_and_overlapping_source_rows_rejected(self):
        changed = self.training.copy(); changed.loc[0, 'contract_date'] = pd.Timestamp('2026-09-01')
        for training in [changed, self.training.assign(source_csv_row=['target','1','2'])]:
            with self.assertRaises(ValueError): price_free_queries(training, self.targets, self.protocol, 'contract_lag')

    def test_october_or_other_target_periods_rejected(self):
        for day in ['2026-08-31', '2026-10-01']:
            self.targets['contract_date'] = pd.Timestamp(day)
            with self.assertRaises(ValueError): price_free_queries(self.training, self.targets, self.protocol, 'contract_lag')

    def test_monthly_assumption_cannot_use_road_code_before_month_matures(self):
        self.training.loc[:1, 'public_road_code'] = ''
        query = price_free_queries(self.training, self.targets, self.protocol, 'monthly_mature')
        self.assertEqual(query.iloc[0].public_road_code, '')

    def test_same_row_metrics_match_manual_arithmetic_and_exclusions(self):
        features = pd.DataFrame({'hist_complex_count': [3, 0, 4], 'hist_complex_ppsm_median': [100., np.nan, 100.],
            'area': [59., 84., 100.]})
        actual = np.array([100., 200., 400.])
        predictions = {'reviewed_candidate': np.array([110., 999., 380.]),
            'serving_baseline': np.array([120., 200., 440.]), 'same_training_baseline': np.array([120., 300., 440.])}
        summary, per_id = summarize(actual, predictions, features, np.array(['A','B','A']))
        self.assertEqual(summary['supported_rows'], 2)
        self.assertEqual(summary['unsupported_rows'], 1)
        self.assertEqual(summary['paired_supported_rows']['reviewed_candidate']['mae_manwon'], 15.)
        self.assertEqual(summary['paired_supported_rows']['reviewed_candidate']['within_10_percent_count'], 2)
        self.assertEqual(summary['relative_supported_mae_reduction']['same_training_baseline'], .5)
        self.assertEqual(sum(x['rows'] for x in per_id), 3)

    def test_empty_segment_has_no_invented_score(self):
        self.assertIsNone(paired_metrics([1.], {'model': [1.]}, [False]))


if __name__ == '__main__': unittest.main()
