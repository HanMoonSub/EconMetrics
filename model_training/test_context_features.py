"""Leakage, baseline-equivalence and protocol tests for the context comparison."""
import copy
import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
import pandas as pd

from compare_context_features import (ROOT, PROTOCOL, EVENT_MANIFEST, EVENT_REGISTRY,
                                      development_data, event_eligibility, sha, verify_protocol)
from compare_history_features import join_rates
from compare_public_features import TARGET
from contextual_trade_models import CALENDAR, EXTRA, calendar_features, predict_contextual
from segmented_trade_models import predict_bundle
from test_segmented_models import prepared_rows


class ContextFeatureTests(unittest.TestCase):
    def setUp(self):
        self.protocol = json.loads((ROOT / PROTOCOL).read_text())
        self.small = copy.deepcopy(self.protocol)
        self.small['forest']['n_estimators'] = 2
        self.small['minimum_warm_training_rows'] = 2

    def prepared(self, count=12):
        result = calendar_features(prepared_rows(count))
        result['base_rate_pct'] = 3.0
        return result

    def test_baseline_exactly_matches_existing_split_model(self):
        train, held = self.prepared(), self.prepared(2)
        held.loc[1, 'hist_complex_count'] = 0
        held.loc[1, 'hist_complex_ppsm_median'] = np.nan
        old, _ = predict_bundle(train, held, self.small)
        actual, routing = predict_contextual(train, held.drop(columns=TARGET), self.small, 'split_residual')
        np.testing.assert_array_equal(old['split_residual'], actual)
        self.assertEqual((routing['warm_route_rows'], routing['cold_route_rows']), (1, 1))

    def test_query_labels_cannot_change_any_candidate_prediction(self):
        train, held = self.prepared(), self.prepared(3)
        for candidate in EXTRA:
            without, _ = predict_contextual(train, held.drop(columns=TARGET), self.small, candidate)
            changed = held.copy(); changed[TARGET] = -999999
            after, _ = predict_contextual(train, changed, self.small, candidate)
            np.testing.assert_array_equal(without, after)

    def test_calendar_values_from_query_fields_only(self):
        query = pd.DataFrame({'contract_date': ['2024-01-01', '2024-04-01'], 'built_year': [2000, 2020]})
        result = calendar_features(query)
        self.assertEqual(result['calendar_elapsed_days'].tolist(), [0, 91])
        self.assertEqual(result['building_age_years'].tolist(), [24, 4])
        np.testing.assert_allclose(result['calendar_month_sin'], [0, 1])
        np.testing.assert_allclose(result['calendar_month_cos'], [1, 0], atol=1e-12)

    def test_invalid_year_and_calendar_overwrite_rejected(self):
        query = pd.DataFrame({'contract_date': ['2024-01-01'], 'built_year': [2025]})
        with self.assertRaises(ValueError): calendar_features(query)
        with self.assertRaises(ValueError): calendar_features(self.prepared())

    def test_rate_uses_next_day_not_change_day(self):
        query = pd.DataFrame({'contract_date': pd.to_datetime(['2025-02-25', '2025-02-26'])})
        events = [dict(change_date='2024-01-01', available_from='2024-01-02', value_pct='3.00'),
                  dict(change_date='2025-02-25', available_from='2025-02-26', value_pct='2.75')]
        self.assertEqual(join_rates(query, events)['base_rate_pct'].tolist(), [3.0, 2.75])

    def test_missing_context_is_not_zero_filled(self):
        held = self.prepared(2); held.loc[0, 'base_rate_pct'] = np.nan
        with self.assertRaises(ValueError): predict_contextual(self.prepared(), held, self.small, 'split_rate')

    def test_unknown_candidate_rejected(self):
        with self.assertRaises(ValueError):
            predict_contextual(self.prepared(), self.prepared(2), self.small, 'split_ctx')

    def test_low_warm_training_uses_same_cold_fallback(self):
        small = copy.deepcopy(self.small); small['minimum_warm_training_rows'] = 1000
        actual, routing = predict_contextual(self.prepared(), self.prepared(2), small, 'split_calendar_rate')
        self.assertFalse(routing['warm_model_fitted'])
        self.assertEqual(routing['cold_route_rows'], 2)
        self.assertTrue(np.isfinite(actual).all())

    def test_reserved_and_conflict_prices_not_parsed(self):
        base = dict(area='80', floor='10', built_year='2000', price_manwon='20000',
                    contract_date='2025-01-01', sggCd='43113', umdCd='12345', aptSeq='43113-1',
                    cdealType='', cdealDay='', source_csv_row='2')
        rows = [base, {**base, 'contract_date': '2026-07-01', 'price_manwon': 'DO_NOT_PARSE', 'source_csv_row': '3'},
                {**base, 'aptSeq': '43113-51', 'price_manwon': 'DO_NOT_PARSE', 'source_csv_row': '4'}]
        data, reserved, excluded = development_data(rows, self.protocol)
        self.assertEqual((len(data), reserved, excluded), (1, 1, 1))

    def test_october_rows_and_private_schema_rejected(self):
        row = dict(contract_date='2026-10-01', aptSeq='43113-1')
        with self.assertRaises(ValueError): development_data([row], self.protocol)
        row.update(contract_date='2025-01-01', area='80', floor='10', built_year='2000', price_manwon='20000',
                   sggCd='43113', umdCd='12345', cdealType='', cdealDay='', source_csv_row='2', entrance_x='0')
        with self.assertRaises(ValueError): development_data([row], self.protocol)

    def test_unsafe_protocol_mutations_rejected(self):
        for key in ('score_reserved_rows', 'use_reserved_rows_as_reference', 'serialize_models',
                    'change_serving_model', 'write_per_trade_features_or_predictions', 'event_features_allowed'):
            changed = copy.deepcopy(self.protocol); changed[key] = True
            with self.subTest(key=key), self.assertRaises(ValueError): verify_protocol(ROOT, changed)
        changed = copy.deepcopy(self.protocol); changed['forest']['n_estimators'] = 999
        with self.assertRaises(ValueError): verify_protocol(ROOT, changed)

    def test_unverified_event_history_cannot_enter_model(self):
        result = event_eligibility(ROOT)
        self.assertEqual(result['status'], 'excluded_from_model_comparison')
        self.assertEqual(result['event_columns_fitted'], [])
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            (root / EVENT_REGISTRY).parent.mkdir(parents=True)
            (root / EVENT_REGISTRY).write_bytes((ROOT / EVENT_REGISTRY).read_bytes())
            manifest = json.loads((ROOT / EVENT_MANIFEST).read_text())
            manifest['historical_first_publication_or_revision_history_verified'] = True
            (root / EVENT_MANIFEST).write_text(json.dumps(manifest))
            with self.assertRaises(ValueError): event_eligibility(root)


if __name__ == '__main__': unittest.main()
