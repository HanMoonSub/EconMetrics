"""Current-date trial contract, version isolation and no fallback estimates."""
from datetime import date
import json
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from backend.main import create_app
from backend.trial import TrialEstimator, TrialInput, POLICY, ROOT, register_trial
from backend.research_demo import DemoUnavailable


class TrialTests(unittest.TestCase):
    def setUp(self):
        self.policy = json.loads(POLICY.read_text())
        model = json.loads((ROOT / 'model_training/reviewed_candidate_plan_20261103.json').read_text())['model']
        self.reference = pd.DataFrame([{'source_csv_row': str(i), 'contract_date': pd.Timestamp(day),
            'aptSeq': '43113-1', 'sggCd': '43113', 'dong_code': '4311310000', 'public_road_code': '431130000001',
            'area': 80., 'floor': 10, 'built_year': 2000, 'price_manwon': 10000. + i}
            for i, day in enumerate(['2025-11-04', '2026-07-01', '2026-08-01', '2026-09-30'])])
        bounds = {'area': {'min': 14.98, 'max': 239.3692}, 'floor': {'min': 1, 'max': 49},
                  'built_year': {'min': 1981, 'max': 2025}}
        self.candidate = SimpleNamespace(bundle={}, plan={'model': model}, data=SimpleNamespace(review=SimpleNamespace(
            policy={'scope': {'feature_bounds': bounds, 'known_conflict_ids': ['43113-51']}},
            items={'43113-1': {'selection_status': 'selectable', 'built_year': 2000, 'dong_code': '4311310000'}})))
        self.input = {'region_code': '43113', 'apartment_id': '43113-1', 'area': 80., 'floor': 10, 'built_year': 2000}
        self.clock = patch('backend.trial.today_seoul', return_value=date(2026, 11, 4)).start()
        self.addCleanup(patch.stopall)

    def estimator(self):
        return TrialEstimator(self.candidate, self.reference, self.policy)

    def test_real_day_query_has_no_target_and_matches_window_counts(self):
        service = self.estimator()
        def predict(bundle, frame):
            self.assertNotIn('price_manwon', frame)
            self.assertEqual(frame.iloc[0].contract_date, pd.Timestamp('2026-11-04'))
            self.assertEqual(frame.iloc[0].hist_complex_count, 4)
            return np.array([12345.])
        with patch('backend.trial.predict_prepared', side_effect=predict): result = service.predict(TrialInput(**self.input))
        self.assertEqual(result['reference_rows'], 4)
        self.assertEqual(result['forecast_start_inclusive'], '2026-11-05')
        self.assertEqual(result['forecast_end_inclusive'], '2026-12-04')
        self.assertEqual(result['data_end_date'], '2026-09-30')
        self.assertFalse(result['final_evaluation_complete'])

    def test_next_day_sliding_window_removes_old_boundary_row(self):
        service = self.estimator(); self.clock.return_value = date(2026, 11, 5)
        def predict(bundle, frame):
            self.assertEqual(frame.iloc[0].hist_complex_count, 3)
            return np.array([12345.])
        with patch('backend.trial.predict_prepared', side_effect=predict): result = service.predict(TrialInput(**self.input))
        self.assertEqual(result['reference_rows'], 3)
        self.assertEqual(result['reference_start_inclusive'], '2025-11-05')

    def test_blocked_or_not_yet_available_requests_never_call_a_model(self):
        service = self.estimator()
        with patch('backend.trial.predict_prepared') as predict:
            for change in [{'area': 300}, {'built_year': 2001}, {'apartment_id': '43113-51'}]:
                with self.assertRaises(DemoUnavailable): service.predict(TrialInput(**{**self.input, **change}))
            self.clock.return_value = date(2026, 11, 3)
            with self.assertRaises(DemoUnavailable): service.predict(TrialInput(**self.input))
        predict.assert_not_called()

    def test_insufficient_history_and_changed_clock_have_no_result(self):
        self.reference = self.reference.iloc[:2]
        with patch('backend.trial.predict_prepared') as predict, self.assertRaises(DemoUnavailable):
            self.estimator().predict(TrialInput(**self.input))
        predict.assert_not_called()

    def test_midnight_change_rejects_an_already_computed_price(self):
        service = self.estimator()
        self.clock.side_effect = [date(2026, 11, 4), date(2026, 11, 5)]
        with patch('backend.trial.predict_prepared', return_value=np.array([12345.])), self.assertRaises(DemoUnavailable) as error:
            service.predict(TrialInput(**self.input))
        self.assertEqual(error.exception.code, 'date_changed')

    def test_areas_are_exact_sorted_unique_and_specific_to_selected_id(self):
        older = self.reference.iloc[:1].copy()
        older['contract_date'] = pd.Timestamp('2024-01-01')
        older['area'] = 79.995
        near = older.copy(); near['area'] = 80.001
        other = older.copy(); other['aptSeq'] = '43113-2'; other['area'] = 120.
        inventory = pd.concat([self.reference, older, near, other], ignore_index=True)
        service = TrialEstimator(self.candidate, self.reference, self.policy, area_reference=inventory)
        result = service.areas('43113-1')
        self.assertEqual(result['areas'], [79.995, 80., 80.001])
        self.assertFalse(result['complete_type_inventory'])
        self.assertEqual(result['source'], 'reviewed_trade_observations')
        self.assertEqual(len(service.reference), len(self.reference))

    def test_area_inventory_rejects_future_rows_without_model_calls(self):
        invalid = self.reference.copy(); invalid.loc[0, 'contract_date'] = pd.Timestamp('2026-10-01')
        with patch('backend.trial.predict_prepared') as predict, self.assertRaises(ValueError):
            TrialEstimator(self.candidate, self.reference, self.policy, area_reference=invalid)
        predict.assert_not_called()

    def test_no_observed_area_is_an_empty_inventory_not_a_fabricated_type(self):
        self.candidate.data.review.items['43113-2'] = dict(self.candidate.data.review.items['43113-1'])
        self.assertEqual(self.estimator().areas('43113-2')['areas'], [])

    def test_v1_http_catalog_schema_and_sanitized_error_contract(self):
        app = create_app(); register_trial(app, loader=self.estimator)
        with TestClient(app) as client, patch('backend.trial.predict_prepared', return_value=np.array([12345.])):
            self.assertEqual(client.get('/api/v1/model').json()['as_of_date'], '2026-11-04')
            result = client.post('/api/v1/predictions', json=self.input)
            self.assertEqual(result.status_code, 200)
            self.assertEqual(result.json()['inputs'], {'area': 80., 'floor': 10, 'built_year': 2000})
            page = client.get('/api/v1/apartments?q=가경자이').json()
            self.assertEqual(page['total'], 1)
            self.assertEqual(page['items'][0]['apartment_id'], '43113-540')
            self.assertNotIn('experimental_price_available', page)
            self.assertEqual(client.get('/api/v1/apartments/43113-1/areas').json()['areas'], [80.])
            self.assertEqual(client.get('/api/v1/apartments/43113-999999/areas').status_code, 404)
            self.assertEqual(client.get('/api/v1/model').status_code, 200)
            for extra in [{'as_of_date': '1900-01-01'}, {'actual_price': 'private-marker'}, {'model_path': 'private-marker'}]:
                bad = client.post('/api/v1/predictions', json={**self.input, **extra})
                self.assertEqual(bad.status_code, 422); self.assertNotIn('private-marker', bad.text)
            bad = client.post('/api/v1/predictions', json={**self.input, 'apartment_id': '43113-51'})
            self.assertEqual(bad.status_code, 409); self.assertNotIn('predicted_price', bad.json())
            schema = client.get('/openapi.json').json()
            self.assertIn('TrialPrediction', schema['components']['schemas'])
        self.assertIsNone(app.state.trial_estimator)

    def test_unavailable_trial_has_no_baseline_fallback(self):
        app = create_app()
        def fail(): raise ValueError('private-marker')
        register_trial(app, loader=fail)
        with TestClient(app) as client:
            result = client.post('/api/v1/predictions', json=self.input)
            self.assertEqual(result.status_code, 503); self.assertNotIn('private-marker', result.text)
            self.assertNotIn('predicted_price', result.json())
            self.assertEqual(client.get('/api/v1/apartments/43113-1/areas').status_code, 503)
            self.assertEqual(client.get('/health').status_code, 200)


if __name__ == '__main__': unittest.main()
