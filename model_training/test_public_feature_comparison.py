"""Synthetic tests for temporal partitioning and feature eligibility boundaries."""
import copy
import json
import unittest

import numpy as np
import pandas as pd

from compare_public_features import (MARKET, PROTOCOL_PATH, ROOT, TARGET, feature_columns,
                                     make_estimator, metrics, prepare_development, screen,
                                     validate_trades, windows)


def trade(day, row_id, **extra):
    return {'area': '80', 'floor': '10', 'built_year': '2000', 'price_manwon': '30000',
            'contract_date': day, 'source_csv_row': str(row_id), 'sggCd': '43113',
            'umdCd': '12345', 'aptSeq': 'synthetic-apartment', 'cdealType': '',
            'cdealDay': '', **extra}


def macro_events():
    rates = [{'change_date': '2025-05-29', 'available_from': '2025-05-30', 'value_pct': '2.5'}]
    market = [{'region_code': '43113', 'reference_period': '2025-08',
               'observation_end': '2025-08-31', 'archive_posted_date': '2025-09-15',
               'available_from': '2025-09-16', 'mom_pct': '1', 'three_month_pct': '2'},
              {'region_code': '43113', 'reference_period': '2025-09',
               'observation_end': '2025-09-30', 'archive_posted_date': '2025-10-15',
               'available_from': '2025-10-16', 'mom_pct': '3', 'three_month_pct': '4'}]
    return rates, market


class PublicFeatureComparisonTests(unittest.TestCase):
    def setUp(self):
        self.protocol = json.loads((ROOT / PROTOCOL_PATH).read_text())

    def test_region_cancelled_duplicate_and_extended_inputs_are_rejected(self):
        for extra in [{'sggCd': '00000'}, {'cdealDay': '2026-01-01'}, {'umdCd': ''},
                      {'area': 'nan'}, {'price_manwon': '0'}, {'floor': '1.5'},
                      {'built_year': '2027'}, {'unexpected_private_field': 'synthetic'}]:
            with self.subTest(fields=list(extra)), self.assertRaises(ValueError):
                validate_trades([trade('2025-10-01', 2, **extra)], self.protocol)
        with self.assertRaises(ValueError):
            validate_trades([trade('2025-10-01', 2), trade('2025-10-02', 2)], self.protocol)

    def test_market_never_uses_a_later_edition_or_the_publication_day(self):
        rates, market = macro_events()
        rows = [trade('2025-10-15', 2), trade('2025-10-16', 3)]
        data, reserved, summary = prepare_development(rows, rates, market, self.protocol)
        self.assertEqual(data[MARKET[0]].tolist(), [1., 3.])
        self.assertEqual(summary['publication_after_contract_violations'], 0)
        self.assertEqual(reserved, 0)

    def test_missing_past_market_value_is_not_imputed_from_the_future(self):
        rates, market = macro_events()
        with self.assertRaises(ValueError):
            prepare_development([trade('2025-09-01', 2)], rates, market, self.protocol)

    def test_reserved_targets_cannot_enter_development_data(self):
        rates, market = macro_events()
        rows = [trade('2025-10-01', 2), trade('2026-07-01', 3)]
        before, count, _ = prepare_development(rows, rates, market, self.protocol)
        rows[-1]['price_manwon'] = '999999999'
        after, other_count, _ = prepare_development(rows, rates, market, self.protocol)
        pd.testing.assert_frame_equal(before, after)
        self.assertEqual(count, other_count)
        self.assertEqual(count, 1)

    def test_splits_enforce_gap_and_never_include_reserved_dates(self):
        days = pd.date_range('2025-09-01', '2026-08-31', freq='D')
        data = pd.DataFrame({'contract_date': days})
        validations = []
        for start, train, validation in windows(data, self.protocol):
            self.assertLess(train['contract_date'].max(), pd.Timestamp(start) - pd.Timedelta(days=30))
            self.assertTrue(validation['contract_date'].lt('2026-07-01').all())
            validations.extend(validation['contract_date'].tolist())
        self.assertEqual(len(validations), len(set(validations)))

    def test_overlapping_or_reserved_validation_windows_are_rejected(self):
        data = pd.DataFrame({'contract_date': pd.date_range('2025-09-01', '2026-08-31')})
        for windows_config in [[['2026-06-01', '2026-08-01']],
                               [['2026-01-01', '2026-03-01'], ['2026-02-01', '2026-04-01']]]:
            protocol = copy.deepcopy(self.protocol)
            protocol['validation_windows'] = windows_config
            with self.assertRaises(ValueError):
                list(windows(data, protocol))

    def test_encoder_learns_only_training_categories_and_ignores_targets(self):
        train = pd.DataFrame({'area': [70., 90.], 'floor': [1, 10], 'built_year': [2000, 2010],
                              'dong_code': ['synthetic-a', 'synthetic-b'], TARGET: [1, 999]})
        model = make_estimator('dong', {'n_estimators': 5, 'random_state': 42, 'n_jobs': 1})
        model.fit(train, [20000, 40000])
        unseen = train.iloc[[0]].copy(); unseen['dong_code'] = 'synthetic-unseen'
        original = model.predict(unseen)
        unseen[TARGET] = 999999999
        np.testing.assert_array_equal(original, model.predict(unseen))
        self.assertNotIn('synthetic-unseen', model.named_steps['features'].named_transformers_['dong'].categories_[0])
        for candidate in self.protocol['candidates']:
            numeric, categorical = feature_columns(candidate)
            self.assertNotIn(TARGET, numeric + categorical)
            self.assertNotIn('aptSeq', numeric + categorical)
            self.assertNotIn('macro_bok_base_rate_pct', numeric + categorical)

    def test_pooled_metrics_use_rows_and_rmse_not_average_fold_rmse(self):
        result = metrics([100, 100, 100], [100, 100, 130])
        self.assertEqual(result['mae_manwon'], 10)
        self.assertAlmostEqual(result['rmse_manwon'], (900 / 3) ** .5)
        self.assertEqual(result['within_10_percent_count'], 2)

    def test_screening_rejects_mean_gain_with_one_regressing_window(self):
        def result(mae, folds, coverage=.75):
            return {'pooled': {'mae_manwon': mae, 'within_10_percent_rate': coverage},
                    'folds': [{'mae_manwon': value} for value in folds]}
        results = {'baseline': result(100, [100, 100, 100]),
                   'dong': result(90, [80, 90, 110]),
                   'market': result(90, [90, 90, 90], .70),
                   'dong_market': result(90, [90, 90, 90])}
        decision = screen(results, self.protocol)
        self.assertFalse(decision['dong']['advance_for_further_research'])
        self.assertFalse(decision['market']['advance_for_further_research'])
        self.assertTrue(decision['dong_market']['advance_for_further_research'])

    def test_screening_rejects_comparisons_with_missing_windows(self):
        baseline = {'pooled': {'mae_manwon': 100}, 'folds': [{'mae_manwon': 100}]}
        candidate = {'pooled': {'mae_manwon': 50}, 'folds': []}
        with self.assertRaises(ValueError):
            screen({'baseline': baseline, 'dong': candidate}, self.protocol)

    def test_zero_baseline_error_is_not_a_division_or_an_improvement(self):
        def result(value):
            return {'pooled': {'mae_manwon': value, 'within_10_percent_rate': 1.0},
                    'folds': [{'mae_manwon': value}]}
        decision = screen({'baseline': result(0), 'dong': result(0)}, self.protocol)['dong']
        self.assertIsNone(decision['relative_mae_reduction'])
        self.assertFalse(decision['advance_for_further_research'])

if __name__ == '__main__':
    unittest.main()
