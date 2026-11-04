"""Support metadata and unchanged-candidate diagnostic checks."""
import copy
import json
import unittest

import numpy as np
import pandas as pd

from compare_public_features import ROOT, TARGET
from compare_segmented_models import PROTOCOL as MODEL_PROTOCOL
from diagnose_history_support import (PROTOCOL, assert_same_metrics, fixed_split_prediction,
                                     independent_counts, summarize, validate_protocol)
from prediction_support import describe_support, history_group
from segmented_trade_models import predict_bundle
from test_segmented_models import prepared_rows, trade


class PredictionSupportTests(unittest.TestCase):
    def setUp(self):
        self.model = json.loads((ROOT / MODEL_PROTOCOL).read_text())
        self.diagnostic = json.loads((ROOT / PROTOCOL).read_text())

    def test_count_boundaries_preserve_zero_one_two_and_three_or_more(self):
        self.assertEqual([history_group(n) for n in [0, 1, 2, 3, 999]],
                         ['zero', 'one', 'two', 'three_or_more', 'three_or_more'])
        self.assertEqual(history_group(np.int64(2)), 'two')
        for bad in [-1, 1.0, True, '2', None, np.nan]:
            with self.subTest(value=bad), self.assertRaises(ValueError):
                history_group(bad)

    def test_all_peer_levels_are_descriptive_and_never_confidence(self):
        scopes = ['training_fallback', 'region', 'broad_dong', 'similar_dong', 'similar_road']
        for level, scope in enumerate(scopes):
            description = describe_support(0, level)
            self.assertEqual(description['peer_scope'], scope)
            self.assertFalse(description['history_route_eligible'])
            self.assertIn('no_recent_history', description['caution_codes'])
            self.assertNotIn('confidence', description)
            self.assertNotIn('predicted_price', description)
        for bad in [-1, 5, True, 1.0, None]:
            with self.subTest(value=bad), self.assertRaises(ValueError):
                describe_support(0, bad)

    def test_partial_history_remains_limited_even_with_good_road_peers(self):
        for n in [1, 2]:
            self.assertEqual(describe_support(n, 4)['history_status'], 'limited_history')
            self.assertEqual(describe_support(n, 4)['caution_codes'], ['limited_history'])
        self.assertEqual(describe_support(3, 0)['history_status'], 'history_available')
        self.assertTrue(describe_support(3, 0)['history_route_eligible'])
        self.assertEqual(describe_support(0, 0)['caution_codes'], ['no_recent_history', 'training_fallback'])

    def test_count_oracle_obeys_day_bounds_identity_and_does_not_read_query_price(self):
        training = pd.DataFrame([trade('2024-07-01', 2), trade('2024-06-30', 3),
                                 trade('2025-05-31', 4), trade('2025-06-01', 5),
                                 trade('2025-04-01', 6, apt='other')])
        query = pd.DataFrame([trade('2025-07-01', 100)]).drop(columns=TARGET)
        np.testing.assert_array_equal(independent_counts(training, query, self.model), [2])

    def test_specialized_prediction_matches_original_bundle_and_ignores_query_targets(self):
        model = copy.deepcopy(self.model)
        model['forest']['n_estimators'] = 2
        model['minimum_warm_training_rows'] = 2
        training, held = prepared_rows(), prepared_rows(4)
        held['hist_complex_count'] = [0, 1, 2, 3]
        original, _ = predict_bundle(training, held, model)
        current, fitted = fixed_split_prediction(training, held, model)
        self.assertTrue(fitted)
        np.testing.assert_array_equal(current, original['split_residual'])
        held[TARGET] *= 10000
        changed, _ = fixed_split_prediction(training, held, model)
        np.testing.assert_array_equal(current, changed)
        model['minimum_warm_training_rows'] = 1000
        current, fitted = fixed_split_prediction(training, held, model)
        self.assertFalse(fitted)
        original, _ = predict_bundle(training, held, model)
        np.testing.assert_array_equal(current, original['split_residual'])

    def test_aggregation_empty_cells_and_history_presence_do_not_change_totals(self):
        values = dict(actual=[100., 100., 200., 300.], prediction=[100., 120., 180., 300.],
                      ids=['A', 'B', 'A', 'C'], groups=['zero', 'one', 'two', 'three_or_more'],
                      unseen=[True, False, False, False], levels=[0, 4, 3, 2])
        result = summarize(values)
        self.assertEqual(sum(v['rows'] for v in result['history_groups'].values()), 4)
        self.assertEqual(result['zero_history_training_presence']['unseen_in_training']['rows'], 1)
        self.assertEqual(result['zero_history_training_presence']['seen_in_training']['rows'], 0)
        self.assertIsNone(result['history_groups']['zero']['peer_scopes']['similar_road']['metrics'])

    def test_archived_mismatch_stops_diagnosis(self):
        assert_same_metrics({'rows': 2, 'mae': 100.}, {'rows': 2, 'mae': 100.})
        with self.assertRaises(ValueError):
            assert_same_metrics({'rows': 2, 'mae': 101.}, {'rows': 2, 'mae': 100.})

    def test_protocol_forbids_retuning_reserved_reuse_and_serving_change(self):
        validate_protocol(self.diagnostic, self.model)
        for key in ['tune_models', 'select_new_candidate', 'score_reserved_rows',
                    'use_reserved_rows_as_reference', 'serialize_models', 'write_per_trade_rows', 'change_serving_model']:
            with self.subTest(key=key), self.assertRaises(ValueError):
                validate_protocol({**self.diagnostic, key: True}, self.model)
        with self.assertRaises(ValueError):
            validate_protocol({**self.diagnostic, 'history_threshold': 1}, self.model)


if __name__ == '__main__':
    unittest.main()
