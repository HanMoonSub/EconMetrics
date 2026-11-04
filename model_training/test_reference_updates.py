import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from asof_reference_features import available_on, available_pool, asof_features
from compare_public_features import ROOT, TARGET
from compare_reference_updates import run_fold, verify
from frozen_candidate import predict_prepared
from past_trade_features import FEATURES
from peer_trade_features import PEER_FEATURES
from test_segmented_models import trade


def row(day, identifier, apt='fixture-A', unit=100.):
    result = trade(day, identifier, apt=apt, unit=unit)
    result['source_month'] = pd.Timestamp(day).strftime('%Y%m')
    return result


class ReferenceUpdateTests(unittest.TestCase):
    def setUp(self):
        self.protocol = json.loads((ROOT / 'model_training/context_feature_protocol_20261103.json').read_text())
        self.reference = pd.DataFrame([row('2025-01-01', 2, unit=100), row('2025-01-15', 3, unit=110),
            row('2025-01-31', 4, unit=120), row('2025-02-01', 5, apt='fixture-B', unit=200),
            row('2025-02-15', 6, unit=130), row('2025-03-01', 7, apt='fixture-B', unit=210),
            row('2025-04-01', 8, unit=9999), row('2025-05-01', 9, unit=9999)])

    def query(self, day, identifier=100):
        return pd.DataFrame([row(day, identifier)]).drop(columns=TARGET)

    def test_contract_boundary_requires_strictly_more_than_thirty_days(self):
        before, _ = asof_features(self.reference, self.query('2025-03-02'), self.protocol, 'contract_lag')
        after, _ = asof_features(self.reference, self.query('2025-03-03'), self.protocol, 'contract_lag')
        self.assertEqual(before.iloc[0]['hist_complex_count'], 2)
        self.assertEqual(after.iloc[0]['hist_complex_count'], 3)

    def test_month_end_buffer_and_intraday_day_are_both_required(self):
        before, _ = asof_features(self.reference, self.query('2025-03-02'), self.protocol, 'monthly_mature')
        after, _ = asof_features(self.reference, self.query('2025-03-03'), self.protocol, 'monthly_mature')
        self.assertEqual(before.iloc[0]['hist_complex_count'], 0)
        self.assertEqual(after.iloc[0]['hist_complex_count'], 3)
        self.assertEqual(after.iloc[0]['hist_complex_ppsm_median'], 110.)

    def test_leap_month_and_year_end_availability_dates(self):
        data = pd.DataFrame([row('2024-02-15', 2), row('2025-12-01', 3)])
        self.assertEqual(available_on(data, 'monthly_mature').dt.strftime('%Y-%m-%d').tolist(), ['2024-03-31','2026-01-31'])

    def test_unavailable_prices_including_query_label_cannot_change_statistics(self):
        query = self.query('2025-04-01', 8)
        for mode in ('contract_lag', 'monthly_mature'):
            original, _ = asof_features(self.reference, query, self.protocol, mode)
            changed = self.reference.copy()
            changed.loc[available_on(changed, mode).gt(pd.Timestamp('2025-04-01')), TARGET] *= 100000
            after, _ = asof_features(changed, query, self.protocol, mode)
            pd.testing.assert_frame_equal(original[FEATURES + PEER_FEATURES], after[FEATURES + PEER_FEATURES])

    def test_a_past_price_can_enter_only_after_assumed_availability(self):
        reference = self.reference.copy(); reference.loc[0, TARGET] *= 1000
        before, _ = asof_features(self.reference, self.query('2025-03-02'), self.protocol, 'monthly_mature')
        changed_before, _ = asof_features(reference, self.query('2025-03-02'), self.protocol, 'monthly_mature')
        pd.testing.assert_frame_equal(before, changed_before)
        after, _ = asof_features(self.reference, self.query('2025-03-03'), self.protocol, 'monthly_mature')
        changed_after, _ = asof_features(reference, self.query('2025-03-03'), self.protocol, 'monthly_mature')
        self.assertNotEqual(after.iloc[0]['hist_complex_ppsm_median'], changed_after.iloc[0]['hist_complex_ppsm_median'])

    def test_monthly_training_labels_are_restricted_at_fit_time(self):
        selected = available_pool(self.reference, '2025-04-01', 'monthly_mature')
        self.assertEqual(set(selected['source_month']), {'202501','202502'})
        self.assertTrue(available_on(selected,'monthly_mature').le(pd.Timestamp('2025-04-01')).all())

    def test_statistics_match_independent_bruteforce_date_filter(self):
        for mode in ('contract_lag', 'monthly_mature'):
            for day in ('2025-03-03','2025-04-01','2025-05-02','2025-06-01'):
                observed, _ = asof_features(self.reference, self.query(day), self.protocol, mode)
                query_day = pd.Timestamp(day)
                selected = []
                for record in self.reference.to_dict('records'):
                    contract = record['contract_date']
                    publication = contract + pd.Timedelta(days=31) if mode == 'contract_lag' else contract.to_period('M').end_time.normalize() + pd.Timedelta(days=31)
                    if (publication <= query_day and query_day - pd.Timedelta(days=365) <= contract < query_day - pd.Timedelta(days=30)
                            and record['aptSeq'] == 'fixture-A'):
                        selected.append(record[TARGET] / record['area'])
                self.assertEqual(observed.iloc[0]['hist_complex_count'], len(selected))
                if len(selected) >= 3:
                    self.assertEqual(observed.iloc[0]['hist_complex_ppsm_median'], float(np.median(selected)))

    def test_empty_pool_preserves_unknown_statistics_and_missing_code(self):
        query = self.query('2024-01-01'); query['public_road_code'] = ''
        observed, _ = asof_features(self.reference, query, self.protocol, 'monthly_mature')
        self.assertEqual(observed.iloc[0]['hist_complex_count'], 0)
        self.assertTrue(pd.isna(observed.iloc[0]['hist_complex_ppsm_median']))
        self.assertEqual(observed.iloc[0]['peer_road_code_missing'], 1)

    def test_bucket_order_does_not_reorder_query_rows(self):
        query = pd.concat([self.query('2025-06-01', 101), self.query('2025-03-03', 102)], ignore_index=True)
        query.index = [9, 4]
        observed, _ = asof_features(self.reference, query, self.protocol, 'monthly_mature')
        self.assertEqual(observed.index.tolist(), [9,4])
        self.assertEqual(observed['source_csv_row'].tolist(), ['101','102'])

    def test_source_month_disagreement_and_invalid_dates_are_rejected(self):
        changed = self.reference.copy(); changed.loc[0, 'source_month'] = '202502'
        with self.assertRaises(ValueError): available_on(changed, 'monthly_mature')
        query = self.query('2025-03-03'); query['contract_date'] += pd.Timedelta(hours=1)
        with self.assertRaises(ValueError): asof_features(self.reference, query, self.protocol, 'monthly_mature')

    def test_target_access_marker_stops_the_diagnostic(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); marker = root / 'outputs/final_evaluation_20261103/target_access.json'
            marker.parent.mkdir(parents=True); marker.write_text('{}')
            with self.assertRaises(ValueError): verify(root, {})

    def test_fixed_and_updated_predictions_use_the_same_fitted_bundle_per_assumption(self):
        protocol = copy.deepcopy(self.protocol); protocol['forest']['n_estimators'] = 2
        protocol['minimum_warm_training_rows'] = 2
        training = pd.DataFrame([row(pd.Timestamp('2024-09-01') + pd.Timedelta(days=i), 1000+i, unit=100+i%8) for i in range(90)])
        held = pd.DataFrame([row('2025-01-15', 2001), row('2025-02-20',2002)])
        reference = pd.concat([training, held], ignore_index=True)
        seen = []
        def recording(bundle, query):
            self.assertNotIn(TARGET, query)
            seen.append(id(bundle)); return predict_prepared(bundle, query)
        with patch('compare_reference_updates.predict_prepared', side_effect=recording):
            result, actual, predictions, common, ids, row_ids = run_fold('2025-01-01', training, held, reference, protocol)
        self.assertEqual(seen[0], seen[1]); self.assertEqual(seen[2], seen[3]); self.assertNotEqual(seen[0],seen[2])
        self.assertTrue(all(len(value) == 2 for value in predictions.values()))


if __name__ == '__main__': unittest.main()
