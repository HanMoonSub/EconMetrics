"""Contract/error tests plus replay against saved independent model predictions."""
import csv
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
import numpy as np

from backend.main import DIRECTORY, create_app

ROOT = DIRECTORY.parent
EXAMPLE = {'area': 84.5, 'floor': 10, 'built_year': 2015}


class PredictionApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app(allowed_origins=['http://localhost:5173'])
        cls.client_context = TestClient(cls.app)
        cls.client = cls.client_context.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.client_context.__exit__(None, None, None)

    def test_health_and_prediction_contract(self):
        result = self.client.get('/health')
        self.assertEqual(result.status_code, 200)
        self.assertTrue(result.json()['model_ready'])
        self.assertEqual(result.json()['price_unit'], '만원')
        self.assertEqual(result.json()['region_code'], '43113')
        result = self.client.post('/predict', json=EXAMPLE)
        self.assertEqual(result.status_code, 200)
        self.assertEqual(set(result.json()), {'predicted_price'})
        self.assertGreater(result.json()['predicted_price'], 0)
        # Request key order must not become the estimator's feature order.
        reversed_keys = dict(reversed(list(EXAMPLE.items())))
        self.assertEqual(self.client.post('/predict', json=reversed_keys).json(), result.json())

    def test_all_621_saved_predictions_match_api_and_original_metrics(self):
        with (ROOT/'model_training/results/model_v1/test_predictions.csv').open(encoding='utf-8-sig') as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 621)
        actual, predicted = [], []
        for row in rows:
            payload = {'area': float(row['area']), 'floor': int(row['floor']),
                       'built_year': int(row['built_year'])}
            response = self.client.post('/predict', json=payload)
            self.assertEqual(response.status_code, 200)
            price = response.json()['predicted_price']
            self.assertAlmostEqual(price, float(row['predicted_price']), delta=1e-6)
            actual.append(float(row['actual_price'])); predicted.append(price)
        actual, predicted = np.array(actual), np.array(predicted)
        metadata = json.loads((DIRECTORY/'metadata.json').read_text())
        self.assertAlmostEqual(float(np.mean(np.abs(actual-predicted))), metadata['metrics']['mae_manwon'], delta=1e-6)
        self.assertEqual(int(np.sum(np.abs(actual-predicted)/actual <= .1)), 461)

    def test_invalid_inputs_are_422_without_echoing_values(self):
        marker = 'synthetic-private-marker'
        invalid = [dict(EXAMPLE, area=v) for v in [0, -1, 1001, True, '84.5', None]]
        invalid += [dict(EXAMPLE, floor=v) for v in [0, -1, 101, 1.2, True, '10']]
        invalid += [dict(EXAMPLE, built_year=v) for v in [1899, 9999, 2000.5, True, '2015']]
        invalid += [{k:v for k,v in EXAMPLE.items() if k != 'area'},
                    dict(EXAMPLE, extra=marker), {marker: marker}, [], None]
        for payload in invalid:
            with self.subTest(payload_type=type(payload).__name__):
                response = self.client.post('/predict', json=payload)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn(marker, response.text)
                self.assertEqual(response.json()['detail']['code'], 'invalid_input')
        for value in ['NaN', 'Infinity', '-Infinity', '1e999']:
            body = '{"area":'+value+',"floor":10,"built_year":2015}'
            response = self.client.post('/predict', content=body, headers={'Content-Type':'application/json'})
            self.assertEqual(response.status_code, 422)
        self.assertEqual(self.client.post('/predict', content='{', headers={'Content-Type':'application/json'}).status_code, 422)

    def test_cors_preflight_allows_only_configured_origin(self):
        headers = {'Origin':'http://localhost:5173', 'Access-Control-Request-Method':'POST',
                   'Access-Control-Request-Headers':'content-type'}
        response = self.client.options('/predict', headers=headers)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['access-control-allow-origin'], headers['Origin'])
        headers['Origin'] = 'https://example.invalid'
        response = self.client.options('/predict', headers=headers)
        self.assertEqual(response.status_code, 400)
        self.assertNotIn('access-control-allow-origin', response.headers)

    def test_no_runtime_model_download_or_request_selected_model(self):
        response = self.client.post('/predict', json=dict(EXAMPLE, model_path='synthetic-private-model'))
        self.assertEqual(response.status_code, 422)
        self.assertNotIn('synthetic-private-model', response.text)


class ModelFailureTests(unittest.TestCase):
    def unavailable_assertions(self, app):
        with TestClient(app) as client:
            self.assertEqual(client.get('/health').status_code, 503)
            response = client.post('/predict', json=EXAMPLE)
            self.assertEqual(response.status_code, 503)
            self.assertNotIn('predicted_price', response.json())
            self.assertNotIn('private-marker', response.text)
            self.assertNotIn(str(DIRECTORY), response.text)

    def test_missing_model_and_corrupt_metadata_never_return_sample_prices(self):
        self.unavailable_assertions(create_app(model_path=DIRECTORY/'missing-private-marker.pkl'))
        with tempfile.TemporaryDirectory() as directory:
            meta = Path(directory)/'metadata.json';meta.write_text('not-json-private-marker')
            self.unavailable_assertions(create_app(metadata_path=meta))
            corrupt = Path(directory)/'broken.pkl';corrupt.write_bytes(b'invalid-model')
            self.unavailable_assertions(create_app(model_path=corrupt))

    def test_metadata_version_units_and_features_checked_before_loading_pickle(self):
        original = json.loads((DIRECTORY/'metadata.json').read_text())
        with tempfile.TemporaryDirectory() as directory:
            meta = Path(directory)/'metadata.json'
            for key, value in [('sklearn_version','0.0'), ('price_unit','원'),
                               ('features',['floor','area','built_year']), ('region_code','00000')]:
                meta.write_text(json.dumps({**original, key:value}))
                with patch('backend.main.joblib.load') as load:
                    self.unavailable_assertions(create_app(metadata_path=meta))
                    load.assert_not_called()

    def test_wrong_model_schema_is_rejected(self):
        from sklearn.dummy import DummyRegressor
        with patch('backend.main.joblib.load', return_value=DummyRegressor()):
            self.unavailable_assertions(create_app())
        from sklearn.ensemble import RandomForestRegressor
        wrong = RandomForestRegressor()
        wrong.n_features_in_ = 3
        wrong.feature_names_in_ = np.array(['floor','area','built_year'])
        with patch('backend.main.joblib.load', return_value=wrong):
            self.unavailable_assertions(create_app())

    def test_nonfinite_or_failed_inference_marks_model_unavailable(self):
        for output in [np.array([float('nan')]), np.array([float('inf')]), np.array([-1.]), np.array([1.,2.])]:
            app = create_app()
            with TestClient(app) as client:
                with patch.object(app.state.predictor.model, 'predict', return_value=output):
                    response = client.post('/predict', json=EXAMPLE)
                    self.assertEqual(response.status_code, 503)
                    self.assertNotIn('predicted_price', response.json())
                    self.assertEqual(client.get('/health').status_code, 503)
        app = create_app()
        with TestClient(app) as client:
            with patch.object(app.state.predictor.model, 'predict', side_effect=RuntimeError('private-marker')):
                response = client.post('/predict', json=EXAMPLE)
                self.assertEqual(response.status_code, 503)
                self.assertNotIn('private-marker', response.text)

    def test_no_pre_lifespan_predictions_and_no_post_shutdown_model(self):
        app = create_app()
        self.assertIsNone(app.state.predictor)
        with TestClient(app) as client:
            self.assertEqual(client.get('/health').status_code, 200)
        self.assertIsNone(app.state.predictor)

    def test_cors_configuration_does_not_allow_wildcards_or_credentials(self):
        for origins in [['*'], ['https://user:private-marker@example.invalid'], ['http://localhost:5173/path']]:
            with self.assertRaises(ValueError):
                create_app(allowed_origins=origins)
        with patch.dict('os.environ', {'CORS_ALLOWED_ORIGINS':'https://example.com, http://localhost:5173/'}):
            with TestClient(create_app()) as client:
                result = client.options('/predict', headers={'Origin':'https://example.com',
                                         'Access-Control-Request-Method':'POST'})
                self.assertEqual(result.headers['access-control-allow-origin'], 'https://example.com')


if __name__ == '__main__':
    unittest.main()
