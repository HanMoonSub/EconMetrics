"""Verify real spatial inference routing, missing support and version isolation."""
from copy import deepcopy
from datetime import date
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np
import pandas as pd

from backend.main import create_app
from backend.research_demo import DemoUnavailable
from backend import spatial_trial as spatial
from backend.tests import test_trial as legacy
from backend.trial import TrialInput
from backend.web import create_web_app


class RecordingRatio:
    feature_names_in_ = np.array(spatial.WARM_NUMERIC + list(spatial.SPATIAL_FEATURES) + ['dong_code'])

    def predict(self, frame):
        self.last_inputs = frame.copy()
        return 1 + frame.loc[:, 'loc_bus_count_500m'].to_numpy() * .001


class SpatialTrialTests(unittest.TestCase):
    def setUp(self):
        # Reuse the original reference fixture without discovering its tests twice.
        fixture = legacy.TrialTests()
        fixture.setUp()
        self.addCleanup(fixture.doCleanups)
        fixture.clock.return_value = date(2026, 11, 6)
        self.clock = fixture.clock
        self.base = fixture.estimator()
        self.input = fixture.input
        self.policy = json.loads(spatial.POLICY.read_text())
        row = {'sggCd': '43113', 'aptSeq': '43113-1', 'built_year': 2000}
        for kind in ('elem', 'middle', 'high', 'bus'):
            row.update({f'loc_{kind}_nearest_straight_m': 100., f'loc_{kind}_count_500m': 1,
                        f'loc_{kind}_count_1000m': 2})
        self.bundle = {'format': spatial.FORMAT, 'model_version': spatial.MODEL,
            'source_study_id': spatial.STUDY, 'source_model_sha256': self.policy['source_model_sha256'],
            'source_spatial_sha256': self.policy['source_spatial_sha256'],
            'facility_snapshot_date': '2026-11-06', 'local_web_trial_authorized': True,
            'protocol': self.base.candidate.plan['model'], 'spatial_index': pd.DataFrame([row]),
            'model': {'numeric': spatial.WARM_NUMERIC + list(spatial.SPATIAL_FEATURES), 'model': RecordingRatio()}}
        self.policy['mapped_apartment_years'] = 1

    def estimator(self):
        return spatial.SpatialTrialEstimator(self.base, self.bundle, self.policy)

    def test_all_twelve_measurements_reach_selected_weights_and_change_prediction(self):
        service = self.estimator()
        with patch('backend.trial.predict_prepared') as old:
            first = service.predict(TrialInput(**self.input))
            service.spatial.loc[0, 'loc_bus_count_500m'] = 2
            second = service.predict(TrialInput(**self.input))
        old.assert_not_called()
        frame = self.bundle['model']['model'].last_inputs
        self.assertTrue(set(spatial.SPATIAL_FEATURES).issubset(frame))
        self.assertNotIn('price_manwon', frame)
        self.assertGreater(second['predicted_price'], first['predicted_price'])
        self.assertEqual(first['model_version'], spatial.MODEL)
        self.assertTrue(first['accessibility_features_applied'])
        self.assertEqual(first['reference_rows'], 3)

    def test_wrong_id_or_year_and_missing_spatial_rows_cannot_use_other_measurements(self):
        service = self.estimator()
        service.spatial = service.spatial.iloc[:0]
        for call in (lambda: service.predict(TrialInput(**self.input)),
                     lambda: service.configurations('43113-1'), lambda: service.areas('43113-1')):
            with self.assertRaises(DemoUnavailable) as failure:
                call()
            self.assertEqual(failure.exception.code, 'spatial_features_unavailable')
        with self.assertRaises(DemoUnavailable) as failure:
            self.estimator().predict(TrialInput(**{**self.input, 'built_year': 2001}))
        self.assertEqual(failure.exception.code, 'reported_year_mismatch')

    def test_conflicting_missing_or_invalid_spatial_inputs_stop_initialization(self):
        for mutation in ('conflict', 'duplicate', 'partial', 'negative', 'extra', 'numeric_order'):
            bundle = deepcopy(self.bundle)
            if mutation in ('conflict', 'duplicate'):
                row = bundle['spatial_index'].copy()
                if mutation == 'conflict': row.loc[0, 'loc_bus_nearest_straight_m'] = 120.
                bundle['spatial_index'] = pd.concat([bundle['spatial_index'], row], ignore_index=True)
            elif mutation == 'partial': bundle['spatial_index'].loc[0, 'loc_bus_count_500m'] = np.nan
            elif mutation == 'negative': bundle['spatial_index'].loc[0, 'loc_bus_nearest_straight_m'] = -1
            elif mutation == 'extra': bundle['spatial_index']['latitude'] = 1
            else: bundle['model']['numeric'] = bundle['model']['numeric'][::-1]
            with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                spatial.SpatialTrialEstimator(self.base, bundle, self.policy)

    def test_snapshot_cannot_be_used_before_observation_and_midnight_cannot_return_old_price(self):
        service = self.estimator()
        self.clock.return_value = date(2026, 11, 5)
        with self.assertRaises(DemoUnavailable): service.context()
        self.clock.side_effect = [date(2026, 11, 6), date(2026, 11, 7)]
        with self.assertRaises(DemoUnavailable) as failure:
            service.predict(TrialInput(**self.input))
        self.assertEqual(failure.exception.code, 'date_changed')

    def test_hash_mismatch_is_rejected_before_joblib_deserialization(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / 'bad.joblib'
            path.write_bytes(b'untrusted')
            with patch('backend.spatial_trial.joblib.load') as load, self.assertRaises(ValueError):
                spatial.load_spatial_trial(path)
            load.assert_not_called()

    def test_same_origin_default_web_registers_spatial_contract_and_rejects_extra_inputs(self):
        with TemporaryDirectory() as folder:
            (Path(folder) / 'index.html').write_text('<html>fixture</html>')
            app = create_web_app(folder, enable_demo=False, enable_trial=True, trial_loader=self.estimator)
            with TestClient(app) as client:
                status = client.get('/api/v1/model')
                self.assertEqual(status.status_code, 200)
                self.assertEqual(status.json()['model_version'], spatial.MODEL)
                self.assertEqual(status.json()['accessibility_feature_count'], 12)
                response = client.post('/api/v1/predictions', json=self.input)
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['model_version'], spatial.MODEL)
                self.assertNotIn('spatial_index', response.text)
                self.assertEqual(client.get('/api/v1/apartments/43113-1/configurations').status_code, 200)
                self.assertEqual(client.get('/api/v1/apartments/43113-999999/areas').status_code, 404)
                for extra in ({'loc_bus_count_500m': 999}, {'model_version': 'old'}, {'model_path': 'private-marker'}):
                    bad = client.post('/api/v1/predictions', json={**self.input, **extra})
                    self.assertEqual(bad.status_code, 422)
                    self.assertNotIn('predicted_price', bad.json())
                for path in ('/backend/spatial_trial_policy_20261106.json', '/model.joblib', '/.env'):
                    self.assertEqual(client.get(path).status_code, 404)
                self.assertEqual(client.get('/').status_code, 200)
            self.assertIsNone(app.state.trial_estimator)

    def test_missing_mapping_is_409_without_price_and_other_apartments_remain_available(self):
        service = self.estimator()
        service.spatial = service.spatial.iloc[:0]
        app = create_app()
        spatial.register_spatial_trial(app, loader=lambda: service)
        with TestClient(app) as client:
            response = client.post('/api/v1/predictions', json=self.input)
            self.assertEqual(response.status_code, 409)
            self.assertEqual(response.json()['detail']['code'], 'spatial_features_unavailable')
            self.assertNotIn('predicted_price', response.json())
            self.assertEqual(client.get('/api/v1/model').status_code, 200)

    def test_failed_load_has_no_old_model_fallback_and_preserves_site(self):
        app = create_app()
        def fail(): raise ValueError('private-marker')
        spatial.register_spatial_trial(app, loader=fail)
        with TestClient(app) as client:
            for path, method in (('/api/v1/model', 'get'), ('/api/v1/predictions', 'post')):
                response = getattr(client, method)(path, **({'json': self.input} if method == 'post' else {}))
                self.assertEqual(response.status_code, 503)
                self.assertNotIn('private-marker', response.text)
                self.assertNotIn('predicted_price', response.json())
            self.assertEqual(client.get('/health').status_code, 200)


if __name__ == '__main__': unittest.main()
