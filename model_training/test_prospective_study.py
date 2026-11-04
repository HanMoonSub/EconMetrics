"""Meaningful leakage, fixed-cohort, blocking and future-linkage checks."""
from datetime import timedelta
import unittest
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd

import prospective_study as study


def event(identifier='43113-1', price=100, blocked=False):
    return {'request': {'apartment_id': identifier, 'area': 50.0, 'floor': 5,
        'built_year': 2000, 'past_configuration_rows': 2, 'as_of_date': '2026-11-04'},
        'own_reference_rows': 3, 'blocking_reasons': ['insufficient_own_history'] if blocked else [],
        'predictions_manwon': None if blocked else {'candidate': price, 'serving_baseline': 125,
                                                     'past_unit_median': 120}}


def outcome(identifier='43113-1', day='2026-11-05', amount='100', **extra):
    result = {'aptSeq': identifier, 'sggCd': '43113', 'excluUseAr': '50.000',
        'floor': '5', 'buildYear': '2000', 'dealYear': day[:4], 'dealMonth': day[5:7],
        'dealDay': day[8:10], 'dealAmount': amount, 'cdealType': '', 'cdealDay': '',
        'identical_raw_row_flag': '0'}
    result.update(extra)
    return result


def protocol():
    return {'target_start_inclusive': '2026-11-05', 'target_end_inclusive': '2026-12-04',
        'minimum_matched_requests': 100, 'minimum_distinct_ids': 20,
        'minimum_within_10_rate': .8, 'minimum_mae_reduction_vs_each': .05}


class ProspectiveStudyTests(unittest.TestCase):
    def test_exact_attributes_normalize_area_but_not_floor(self):
        row = {'aptSeq': '43113-1', 'sggCd': '43113', 'area': '50.000', 'floor': '5', 'built_year': '2000'}
        self.assertEqual(study.group_key(row), ('43113-1', '50', 5, 2000))
        for name, value in [('area', 'NaN'), ('floor', '5.1'), ('built_year', '2000.2'), ('sggCd', '99999')]:
            with self.subTest(name=name), self.assertRaises((ValueError, ArithmeticError)):
                study.group_key(dict(row, **{name: value}))

    def test_cohort_uses_only_fixed_past_configurations_and_retains_exact_floor(self):
        rows = [dict(aptSeq='43113-1', sggCd='43113', area=a, floor=f, built_year=2000)
                for a, f in [(50, 5), (50.0, 5), (50, 6), (60, 5)]]
        result = study.cohort(pd.DataFrame(rows))
        self.assertEqual(result, [{'apartment_id': '43113-1', 'area': 50.0, 'floor': 5,
                                  'built_year': 2000, 'past_configuration_rows': 2}])

    def test_predicts_saved_weights_and_naive_comparator_without_target_price(self):
        ref = pd.DataFrame([dict(aptSeq='43113-1', public_road_code='public-road') for _ in range(3)])
        policy = {'scope': {'known_conflict_ids': [], 'feature_bounds': {'area': {'min': 1, 'max': 300},
                   'floor': {'min': 1, 'max': 49}, 'built_year': {'min': 1980, 'max': 2025}}}}
        items = {'43113-1': {'selection_status': 'selectable', 'built_year': 2000, 'dong_code': '4311310000'}}
        req = event()['request'].copy(); req.pop('as_of_date')
        baseline = Mock(); baseline.predict.return_value = np.array([125.0])
        def frame(history, query, config):
            self.assertNotIn('price_manwon', query)
            self.assertNotIn('target', query)
            self.assertEqual(query.iloc[0]['public_road_code'], 'public-road')
            self.assertEqual(query.iloc[0]['contract_date'], pd.Timestamp('2026-11-04'))
            return query.assign(hist_complex_count=3, hist_complex_ppsm_median=2.4)
        with patch.object(study, 'feature_frame', side_effect=frame), patch.object(study, 'predict_prepared', return_value=[100]):
            result = study.forecast_batch(ref, [req], policy, items, {'protocol': {}}, baseline, '2026-11-04')
        self.assertEqual(result[0]['predictions_manwon'], {'candidate': 100., 'serving_baseline': 125., 'past_unit_median': 120.})

    def test_insufficient_history_never_calls_either_model(self):
        ref = pd.DataFrame([dict(aptSeq='43113-1', public_road_code='') for _ in range(2)])
        p = {'scope': {'known_conflict_ids': [], 'feature_bounds': {}}}
        items = {'43113-1': {'selection_status': 'selectable', 'built_year': 2000}}
        r = event()['request'].copy(); r.pop('as_of_date')
        baseline = Mock()
        with patch.object(study, 'feature_frame') as features:
            result = study.forecast_batch(ref, [r], p, items, {}, baseline, '2026-11-04')
        features.assert_not_called(); baseline.predict.assert_not_called()
        self.assertIsNone(result[0]['predictions_manwon'])
        self.assertEqual(result[0]['blocking_reasons'], ['insufficient_own_history'])

    def test_same_day_and_beyond_horizon_are_not_future_matches(self):
        for day in ['2026-11-04', '2026-12-05']:
            result = study.score_events([event()], [outcome(day=day)], protocol())
            self.assertEqual(result['status_counts'], {'unmatched': 1})
            self.assertIsNone(result['same_row_metrics'])

    def test_inclusive_last_day_and_exact_attributes_match(self):
        result = study.score_events([event()], [outcome(day='2026-12-04')], protocol())
        self.assertEqual(result['matched_requests'], 1)
        self.assertEqual(result['same_row_metrics']['candidate']['mae_manwon'], 0)
        self.assertEqual(result['same_row_metrics']['candidate']['mape_percent'], 0)
        self.assertFalse(result['meets_engineering_screen'])
        self.assertFalse(result['automatic_adoption'])

    def test_unknown_floor_is_not_same_home_or_convenient_match(self):
        result = study.score_events([event()], [outcome(floor='6')], protocol())
        self.assertEqual(result['status_counts'], {'unmatched': 1})

    def test_ambiguous_cancelled_duplicate_and_blocked_all_stay_in_denominator(self):
        events = [event('43113-' + str(i), blocked=i == 5) for i in range(1, 7)]
        rows = [outcome('43113-1'), outcome('43113-1', amount='120'),
                outcome('43113-2', cdealType='O'), outcome('43113-3', identical_raw_row_flag='1'),
                outcome('43113-5'), outcome('43113-6')]
        result = study.score_events(events, rows, protocol())
        self.assertEqual(result['registered_requests'], 6)
        self.assertEqual(result['status_counts'], {'ambiguous': 1, 'cancelled': 1,
            'duplicate_review_required': 1, 'unmatched': 1, 'blocked': 1, 'matched': 1})
        self.assertEqual(result['matched_fraction_of_registered'], 1 / 6)

    def test_metrics_compare_all_three_on_identical_rows(self):
        result = study.score_events([event(price=110)], [outcome()], protocol())
        values = result['same_row_metrics']
        self.assertEqual([values[k]['rows'] for k in study.MODELS], [1, 1, 1])
        self.assertEqual(values['candidate']['mape_percent'], 10)
        self.assertEqual(values['candidate']['within_10_percent_rate'], 1)
        self.assertAlmostEqual(result['relative_mae_reduction']['past_unit_median'], .5)

    def test_early_evaluate_stops_before_opening_outcome_directory(self):
        p = protocol(); p['target_end_inclusive'] = (study.now_seoul().date() + timedelta(days=30)).isoformat()
        with patch.object(study, 'verify_forecasts', return_value=(p, {}, [])), patch.object(study, 'safe_path') as path:
            with self.assertRaises(ValueError): study.evaluate('does-not-exist', 'not-a-hash')
        path.assert_not_called()

    def test_backdated_record_stops_before_creating_output(self):
        with patch.object(study, 'verify_plan', return_value={'forecast_date': '2026-01-01'}), patch.object(study, 'safe_path') as path:
            with self.assertRaises(ValueError): study.record_forecasts()
        path.assert_not_called()

    def test_source_hash_mismatch_fails_before_prediction(self):
        with self.assertRaises(ValueError): study.check_hashes(study.ROOT, {'backend/model.pkl': 'wrong'})


if __name__ == '__main__':
    unittest.main()
