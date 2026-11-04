import copy
from datetime import date
from pathlib import Path
import tempfile
import unittest

import numpy as np

from compare_regularization import CONFIGS, choose, fit_candidates, verify
from compare_public_features import TARGET
from frozen_candidate import fit_split, predict_prepared
from test_segmented_models import prepared_rows
from audit_reference_age import summarize


def result(mae=100., rate=.8, train=50.):
    return {'pooled': {'mae_manwon': mae, 'within_10_percent_rate': rate},
            'supported': {'mae_manwon': mae},
            'folds': [{'validation': {'mae_manwon': mae}, 'supported_validation_mae': mae,
                       'supported_train_mae': train} for _ in range(9)]}


class RegularizationTests(unittest.TestCase):
    def fixtures(self):
        return {'baseline': result(), 'moderate': result(99., .81, 90.), 'strong': result(110., .79, 100.)}

    def test_better_validation_and_smaller_gap_can_advance(self):
        decision = choose(self.fixtures())
        self.assertEqual(decision['selected_for_further_research'], 'moderate')
        self.assertFalse(decision['serving_model_changed'])
        self.assertFalse(decision['overfitting_ruled_out'])

    def test_worse_validation_cannot_advance_just_by_increasing_training_error(self):
        values = self.fixtures(); values['moderate'] = result(105., .81, 104.)
        self.assertEqual(choose(values)['selected_for_further_research'], 'baseline')

    def test_worse_within_ten_rate_cannot_advance(self):
        values = self.fixtures(); values['moderate']['pooled']['within_10_percent_rate'] = .79
        self.assertEqual(choose(values)['selected_for_further_research'], 'baseline')

    def test_worse_supported_cohort_cannot_hide_in_pooled_improvement(self):
        values = self.fixtures(); values['moderate']['supported']['mae_manwon'] = 101.
        self.assertEqual(choose(values)['selected_for_further_research'], 'baseline')

    def test_worst_window_regression_is_not_hidden_by_average(self):
        values = self.fixtures(); values['moderate']['folds'][0]['validation']['mae_manwon'] = 130.
        self.assertEqual(choose(values)['selected_for_further_research'], 'baseline')

    def test_small_or_missing_gap_reduction_does_not_advance(self):
        values = self.fixtures(); values['moderate'] = result(99., .81, 49.)
        self.assertEqual(choose(values)['selected_for_further_research'], 'baseline')

    def test_unpaired_folds_are_rejected(self):
        values = self.fixtures(); values['moderate']['folds'].pop()
        with self.assertRaises(ValueError): choose(values)

    def test_target_access_marker_prevents_new_model_selection(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); path = root / 'outputs/final_evaluation_20261103/target_access.json'
            path.parent.mkdir(parents=True); path.write_text('{}')
            with self.assertRaises(ValueError): verify(root, {})

    def test_parallel_and_serial_models_give_identical_predictions(self):
        parameters = {'forest': {'n_estimators': 2, 'min_samples_leaf': 5, 'random_state': 42, 'n_jobs': 1},
                      'history_features': {'minimum_complex_trades': 3}, 'peer_features': {}, 'minimum_warm_training_rows': 2}
        train = prepared_rows(120); train['floor'] = np.arange(120) % 20 + 1
        train[TARGET] *= 1 + train['floor'] / 100
        held = train.iloc[:4].drop(columns=TARGET).copy()
        serial = fit_candidates(train, held, parameters, workers=1)
        parallel = fit_candidates(train, held, parameters, workers=3)
        for name in CONFIGS:
            np.testing.assert_array_equal(serial[name]['validation_prediction'], parallel[name]['validation_prediction'])
            np.testing.assert_array_equal(serial[name]['train_prediction'], parallel[name]['train_prediction'])

    def test_prediction_does_not_read_query_targets(self):
        parameters = {'forest': {'n_estimators': 2, 'min_samples_leaf': 5, 'random_state': 42, 'n_jobs': 1},
                      'history_features': {'minimum_complex_trades': 3}, 'minimum_warm_training_rows': 2}
        bundle, _ = fit_split(prepared_rows(30), parameters)
        held = prepared_rows(3)
        before = predict_prepared(bundle, held.drop(columns=TARGET))
        held[TARGET] *= 100000
        np.testing.assert_array_equal(before, predict_prepared(bundle, held))

    def test_reference_age_uses_strict_age_and_pool_cutoffs(self):
        days = {'fixture': [date(2026,3,1), date(2026,3,2), date(2026,3,3), date(2026,4,1)]}
        result = summarize([('fixture', date(2026,5,1)), ('fixture', date(2026,6,30))], days, date(2026,4,1))
        self.assertEqual(result['supported_queries'], 2)
        self.assertEqual(result['reference_pool_coverage_gap_median_days'], 30)
        self.assertEqual(result['reference_pool_coverage_gap_max_days'], 60)
        self.assertEqual(result['last_own_reference_older_than_60_days'], 1)

    def test_no_supported_references_remain_unknown_not_zero_days_old(self):
        result = summarize([('fixture', date(2026,5,1))], {}, date(2026,4,1))
        self.assertEqual(result['supported_queries'], 0)
        self.assertIsNone(result['last_own_reference_age_median_days'])


if __name__ == '__main__': unittest.main()
