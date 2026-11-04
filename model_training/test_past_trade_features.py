"""Independent small-data checks of past-only target-derived features."""
import copy
from contextlib import redirect_stdout
import io
import json
import unittest

import numpy as np
import pandas as pd

from compare_public_features import ROOT, TARGET
from compare_past_trade_features import (PROTOCOL, coverage, development_rows, history_frames,
                                         predict, stress, validate_protocol)
from evaluate_frozen_candidate import group_number, stress_partitions
from past_trade_features import FEATURES, HistoryConfig, PastTradeIndex


def row(day, identifier, complex_id='synthetic-A', dong='synthetic-dong', unit=100., area=10.):
    return {'contract_date': pd.Timestamp(day), 'source_csv_row': str(identifier),
            'aptSeq': complex_id, 'dong_code': dong, 'sggCd': '43113',
            'area': area, 'floor': 10, 'built_year': 2000, TARGET: area * unit}


class PastTradeFeatureTests(unittest.TestCase):
    def setUp(self):
        self.protocol = json.loads((ROOT / PROTOCOL).read_text())
        self.protocol['forest']['n_estimators'] = 2
        self.config = HistoryConfig(minimum_complex_trades=2, minimum_dong_trades=2, minimum_region_trades=3)
        self.reference = pd.DataFrame([
            row('2024-06-30', 2, unit=9999), row('2024-07-01', 3, unit=100),
            row('2025-05-31', 4, unit=200), row('2025-06-01', 5, unit=8888),
            row('2025-07-01', 6, unit=7777), row('2025-08-01', 7, unit=6666)])
        self.query = pd.DataFrame([row('2025-07-01', 6, unit=7777)])

    def test_exact_lookback_and_reporting_boundaries_exclude_self_same_day_and_future(self):
        value = PastTradeIndex(self.reference, self.config).transform(self.query).iloc[0]
        self.assertEqual(value['hist_complex_count'], 2)
        self.assertEqual(value['hist_complex_ppsm_median'], 150)
        self.assertEqual(value['hist_complex_ppsm_mad'], 50)
        self.assertEqual(value['hist_complex_days_since_last'], 31)

    def test_query_price_is_not_required_and_own_or_future_reference_prices_cannot_change_features(self):
        expected = PastTradeIndex(self.reference, self.config).transform(self.query.drop(columns=TARGET))
        changed = self.reference.copy()
        changed.loc[changed['contract_date'].ge('2025-06-01'), TARGET] *= 1000
        actual = PastTradeIndex(changed, self.config).transform(self.query)
        pd.testing.assert_frame_equal(expected, actual)

    def test_fallback_uses_dong_then_region_and_missing_is_not_zero_price(self):
        references = pd.DataFrame([row('2025-05-01', 2, unit=100), row('2025-05-02', 3, unit=200),
                                   row('2025-05-03', 4, complex_id='synthetic-B', dong='other', unit=300)])
        index = PastTradeIndex(references, self.config)
        unknown_complex = pd.DataFrame([row('2025-07-01', 20, complex_id='unknown')])
        dong = index.transform(unknown_complex).iloc[0]
        self.assertEqual((dong['hist_complex_count'], dong['hist_anchor_level'], dong['hist_anchor_ppsm']), (0, 2, 150))
        unknown_complex['dong_code'] = 'unknown-dong'
        region = index.transform(unknown_complex).iloc[0]
        self.assertEqual((region['hist_anchor_level'], region['hist_anchor_ppsm']), (1, 200))
        missing = index.transform(pd.DataFrame([row('2024-01-01', 30)])).iloc[0]
        self.assertEqual(missing['hist_anchor_level'], 0)
        self.assertTrue(pd.isna(missing['hist_anchor_ppsm']))

    def test_one_unsupported_complex_trade_keeps_count_but_withholds_price(self):
        value = PastTradeIndex(self.reference.iloc[[2]], self.config).transform(self.query).iloc[0]
        self.assertEqual(value['hist_complex_count'], 1)
        self.assertTrue(pd.isna(value['hist_complex_ppsm_median']))

    def test_moving_a_source_row_to_a_later_query_date_is_rejected(self):
        changed = self.query.copy(); changed['contract_date'] = pd.Timestamp('2025-09-01')
        with self.assertRaises(ValueError):
            PastTradeIndex(self.reference, self.config).transform(changed)

    def test_invalid_reference_values_identifiers_and_regions_are_rejected(self):
        for column, value in [('area', 0), (TARGET, np.inf), ('sggCd', '00000'), ('aptSeq', '')]:
            changed = self.reference.copy(); changed.loc[0, column] = value
            with self.subTest(column=column), self.assertRaises(ValueError):
                PastTradeIndex(changed, self.config)
        duplicate = pd.concat([self.reference, self.reference.iloc[[0]]], ignore_index=True)
        with self.assertRaises(ValueError):
            PastTradeIndex(duplicate, self.config)

    def test_sorted_index_matches_a_bruteforce_date_filter_oracle(self):
        rng = np.random.default_rng(42)
        references = pd.DataFrame([row(pd.Timestamp('2024-01-01') + pd.Timedelta(days=int(day)), i + 2,
                            complex_id='synthetic-' + str(i % 3), dong='dong-' + str(i % 2), unit=float(unit))
                            for i, (day, unit) in enumerate(zip(rng.integers(0, 500, 80), rng.integers(10, 500, 80)))])
        queries = pd.DataFrame([row(pd.Timestamp('2024-01-01') + pd.Timedelta(days=day), 1000 + i,
                                   complex_id='synthetic-' + str(i % 4), dong='dong-' + str(i % 3))
                                for i, day in enumerate(range(60, 700, 37))])
        actual = PastTradeIndex(references, self.config).transform(queries)
        for i, query in queries.iterrows():
            eligible = references[references['contract_date'].ge(query['contract_date'] - pd.Timedelta(days=365))
                                  & references['contract_date'].lt(query['contract_date'] - pd.Timedelta(days=30))]
            for label, selected, minimum in [('complex', eligible[eligible['aptSeq'].eq(query['aptSeq'])], 2),
                                             ('dong', eligible[eligible['dong_code'].eq(query['dong_code'])], 2),
                                             ('region', eligible, 3)]:
                self.assertEqual(actual.loc[i, 'hist_' + label + '_count'], len(selected))
                expected = (selected[TARGET] / selected['area']).median() if len(selected) >= minimum else np.nan
                np.testing.assert_allclose(actual.loc[i, 'hist_' + label + '_ppsm_median'], expected, equal_nan=True)

    def test_feature_frames_and_predictions_never_use_evaluation_prices(self):
        training = self.reference.iloc[:3].copy()
        evaluation = pd.DataFrame([row('2025-07-01', 100, area=50)])
        a, b = history_frames(training, evaluation, self.config)
        changed = evaluation.copy(); changed[TARGET] *= 100
        c, d = history_frames(training, changed, self.config)
        pd.testing.assert_frame_equal(b[FEATURES], d[FEATURES])
        for name in ['history_anchor', 'history_forest']:
            np.testing.assert_array_equal(predict(a, b, name, self.protocol['forest']),
                                          predict(c, d, name, self.protocol['forest']))
        self.assertEqual(predict(a, b, 'history_anchor', self.protocol['forest'])[0], 7500)

    def test_training_only_imputation_handles_early_rows_without_history(self):
        training = pd.DataFrame([row('2025-05-01', 2, unit=100), row('2025-05-02', 3, unit=200)])
        evaluation = pd.DataFrame([row('2025-05-03', 10, complex_id='unknown')])
        a, b = history_frames(training, evaluation, self.config)
        self.assertTrue(b['hist_anchor_ppsm'].isna().all())
        for name in ['history_anchor', 'history_forest']:
            values = predict(a, b, name, self.protocol['forest'])
            self.assertTrue(np.isfinite(values).all() and (values > 0).all())

    def test_reserved_targets_are_not_even_parsed_for_development_selection(self):
        rows = [dict(area='80', floor='10', built_year='2000', price_manwon='30000',
                     contract_date='2025-01-01', source_csv_row='2', sggCd='43113', umdCd='12345',
                     aptSeq='synthetic', cdealType='', cdealDay=''),
                dict(contract_date='2026-09-01', price_manwon='not-a-number')]
        data, reserved = development_rows(rows, self.protocol)
        self.assertEqual(len(data), 1); self.assertEqual(reserved, 1)

    def test_protocol_cannot_enable_reserved_history_scoring_or_serving_changes(self):
        for field in ['score_reserved_rows', 'use_reserved_rows_as_reference', 'serialize_models',
                      'write_per_trade_features_or_predictions', 'change_serving_model']:
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_protocol({**self.protocol, field: True})

    def test_group_stress_excludes_held_complex_from_model_and_reference_pool(self):
        spec = self.protocol['stress']; buckets = {g: [] for g in range(5)}
        for i in range(1000):
            identifier = 'synthetic-complex-' + str(i); g = group_number(identifier, spec['seed'], 5)
            if len(buckets[g]) < 2: buckets[g].append(identifier)
            if all(len(v) == 2 for v in buckets.values()): break
        identifiers = [value for values in buckets.values() for value in values]
        data = pd.DataFrame([row(day, day_index * 10 + i + 2, complex_id=identifier,
                                unit=100 + i * 10)
                             for day_index, day in enumerate(['2024-01-01', '2025-05-01', '2025-12-01',
                                                              '2026-01-15', '2026-06-15'])
                             for i, identifier in enumerate(identifiers)])
        for _, training, held in stress_partitions(data, spec):
            _, features = history_frames(training, held, HistoryConfig(**self.protocol['history_features']))
            self.assertTrue(features['hist_complex_count'].eq(0).all())
        with redirect_stdout(io.StringIO()):
            result = stress(data, self.protocol)
        self.assertEqual(result['held_complex_reference_rows'], 0)
        self.assertEqual(result['results']['history_forest']['pooled']['rows'], 20)


if __name__ == '__main__':
    unittest.main()
