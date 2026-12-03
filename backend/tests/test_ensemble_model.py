"""Ensemble loader/API contract with synthetic trades and stand-in component models."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest

import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from backend import ensemble_model as em
from backend.main import create_app

POLICY = {'model_version': em.MODEL, 'data_end_date': '2026-09-30',
          'adoption_status': 'pending_provisional_evaluation'}


class Ratio:
    """Stand-in learner: predicts ratio 1.0 (or log 0.0), so price = anchor × area."""
    def __init__(self, log=False):
        self.log = log

    def predict(self, frame):
        return np.zeros(len(frame)) if self.log else np.ones(len(frame))


def bundle():
    return {'version': em.MODEL, 'components': em.candidate.COMPONENTS, 'baseline': em.candidate.BASELINE,
            'models': {'rf_ratio_geo': Ratio(), 'gb_log_typeanchor': Ratio(log=True), 'baseline_rf': Ratio()}}


def trades():
    rows = []
    # A: 84㎡ every month at 500/㎡; B: one trade only (cold).
    for month in pd.period_range('2025-09', '2026-09', freq='M'):
        rows.append(('43111-1', 84.0, 5, 42000.0, month.start_time + pd.Timedelta(days=9), '43111', '10100'))
    rows.append(('43114-2', 59.0, 3, 20000.0, pd.Timestamp('2026-06-01'), '43114', '25000'))
    t = pd.DataFrame(rows, columns=['aptSeq', 'area', 'floor', 'price_manwon', 'date', 'sggCd', 'umdCd'])
    t['built_year'] = 2010
    t['ppsm'] = t.price_manwon / t.area
    t['month'] = t.date.dt.to_period('M')
    t['type_key'] = t.aptSeq + '|' + t.area.round(0).astype(int).astype(str)
    for c in em.ex.SPATIAL + em.ex.STATIC:
        t[c] = 1.0
    t['kapt_top_floor'] = 15.0
    return t


def estimator(day='2026-11-12'):
    return em.EnsembleEstimator(bundle(), trades(), POLICY, today=lambda: pd.Timestamp(day))


def client(loader):
    app = create_app()
    em.register_ensemble(app, loader=loader)
    return TestClient(app)


class EnsembleTests(unittest.TestCase):
    def test_price_contract(self):
        with client(estimator) as c:
            body = c.post('/api/v1/ensemble/predictions',
                          json={'apartment_id': '43111-1', 'area': 84.0, 'floor': 7}).json()
        self.assertEqual(body['model_version'], 'cheongju-ensemble-20261111-v1')
        self.assertEqual(body['price_unit'], '만원')
        self.assertEqual(body['reference_end_exclusive'], '2026-10-01')  # data end, not as_of − 30
        self.assertEqual(body['calculation_path'], 'ensemble_mean')
        self.assertAlmostEqual(body['predicted_price'], 42000.0, places=3)
        self.assertAlmostEqual(body['comparison']['naive_complex_median'], 42000.0, places=3)
        self.assertGreaterEqual(body['reference_rows_365d'], 3)
        self.assertFalse(body['final_evaluation_complete'])

    def test_price_ranges_from_policy(self):
        policy = {**POLICY, 'price_interval': {'log_error_quantiles': {'80': [-0.1, 0.1], '90': [-0.2, 0.2]},
                                               'september_coverage': {'80': 0.75, '90': 0.88}}}
        e = em.EnsembleEstimator(bundle(), trades(), policy, today=lambda: pd.Timestamp('2026-11-12'))
        body = e.predict(em.EnsembleInput(apartment_id='43111-1', area=84.0, floor=7))
        r80, r90 = body['price_ranges']
        self.assertEqual(r80['level'], '80')
        self.assertAlmostEqual(r80['low'], round(42000 * np.exp(-0.1), 1))
        self.assertLess(r90['low'], r80['low'])
        self.assertLess(r80['low'], body['predicted_price'])
        self.assertLess(body['predicted_price'], r80['high'])
        self.assertEqual(r90['september_coverage'], 0.88)

    def test_committed_interval_comes_from_ratio_study(self):
        policy = json.loads(em.POLICY.read_text())
        study = json.loads((em.ROOT / 'reports/cheongju_public_20261112/ratio_study.json').read_text())
        self.assertEqual(policy['price_interval']['log_error_quantiles'],
                         study['interval_log_error_quantiles_from_development'])

    def test_recent_trades_summary(self):
        e = estimator()
        # Fixture trades are on floor 5 (저층) monthly; data end 2026-09-30 → Apr..Sep = 6 trades.
        low = e.predict(em.EnsembleInput(apartment_id='43111-1', area=84.0, floor=3))['recent_trades_summary']
        self.assertEqual(low, {'median': 42000.0, 'count': 6, 'start': '2026-04-01', 'end': '2026-09-30',
                               'scope': '같은 면적·저층'})
        mid = e.predict(em.EnsembleInput(apartment_id='43111-1', area=84.0, floor=7))['recent_trades_summary']
        self.assertEqual((mid['scope'], mid['count']), ('같은 면적·전체 층', 6))
        self.assertIsNone(e.recent_summary('43111-1', 86.0, 3))

    def test_future_ranges(self):
        values = em.EnsembleInput(apartment_id='43111-1', area=84.0, floor=3)
        self.assertEqual(estimator().predict(values)['future_ranges'], [])
        ranges = {'horizons': [{'horizon_months': 12, 'log_low': -0.2, 'log_mid': -0.01, 'log_high': 0.25,
                                'point_backtest': {'mape': 0.1145, 'within10': 0.554},
                                'backtest': {'coverage': 0.83, 'worst_year_coverage': 0.48, 'worst_year': 2010}}]}
        e = em.EnsembleEstimator(bundle(), trades(), POLICY, today=lambda: pd.Timestamp('2026-11-12'),
                                 long_horizon=ranges)
        out = e.predict(values)
        (r,) = out['future_ranges']
        price = out['predicted_price']
        self.assertEqual((r['low'], r['high']), (round(price * np.exp(-0.2), 1), round(price * np.exp(0.25), 1)))
        self.assertEqual((r['horizon_months'], r['backtest_coverage'], r['worst_year']), (12, 0.83, 2010))
        self.assertEqual((r['point'], r['point_mape']), (round(price * np.exp(-0.01), 1), 0.1145))

    def test_long_horizon_file_binds_to_service_trades(self):
        with tempfile.TemporaryDirectory() as folder:
            trades_path, ranges_path = Path(folder, 't.csv'), Path(folder, 'r.json')
            trades_path.write_text('a\n1\n')
            body = {'data': {'service_trades_sha256': em.sha256(trades_path)},
                    'horizons': [{'log_low': -0.1, 'log_mid': 0.0, 'log_high': 0.1}]}
            ranges_path.write_text(json.dumps(body))
            self.assertIsNotNone(em.load_long_horizon(trades_path, ranges_path))
            self.assertIsNone(em.load_long_horizon(trades_path, Path(folder, 'missing.json')))
            trades_path.write_text('a\n2\n')
            self.assertIsNone(em.load_long_horizon(trades_path, ranges_path))

    def test_three_year_point_uses_supply_signal(self):
        ranges = {'horizons': [{'horizon_months': 36, 'log_low': -0.3, 'log_mid': -0.01, 'log_high': 0.3,
                                'point_backtest': {'mape': 0.16, 'within10': 0.38},
                                'backtest': {'coverage': 0.88, 'worst_year_coverage': 0.55, 'worst_year': 2011}}]}
        feats = {'start_rel': -0.4, 'start_chg': -0.9, 'permit_rel': -0.5, 'unsold_chg12': 1.4, 'unsold_lvl': 0.7}
        direction = {'horizon_months': 36, 'information_month': '2026-09', 'region_names': {'sido': '충북', 'city': '청주'},
                     'districts': {'43111': {'log_shift': 0.08, 'features': feats,
                                             'contributions': {'start_rel': 0.02, 'start_chg': 0.04, 'permit_rel': 0.0,
                                                               'unsold_chg12': -0.02, 'unsold_lvl': 0.01},
                                             'unsold': {'unsold': 359.0, 'unsold_12m_ago': 86.0}}},
                     'backtest': {'cheongju_mape': 0.152, 'cheongju_within10': 0.418, 'cheongju_flat_mape': 0.162,
                                  'cheongju_flat_within10': 0.375, 'years_better': 3, 'years': 6,
                                  'cheongju_direction_accuracy': 0.786, 'cheongju_always_up_accuracy': 0.75}}
        e = em.EnsembleEstimator(bundle(), trades(), POLICY, today=lambda: pd.Timestamp('2026-11-12'),
                                 long_horizon=ranges, long_direction=direction)
        out = e.predict(em.EnsembleInput(apartment_id='43111-1', area=84.0, floor=3))
        (r,) = out['future_ranges']
        self.assertEqual(r['point_method'], 'supply_model')
        self.assertEqual(r['point'], round(out['predicted_price'] * np.exp(0.08), 1))
        self.assertEqual((r['signal']['direction'], r['point_mape']), ('up', 0.152))
        self.assertEqual(r['signal']['drivers'][0]['detail'], '과거 평균의 41%')
        # another district without a signal keeps the range median
        self.assertIsNone(em.direction_signal(direction, '43114', 36))
        self.assertIsNone(em.direction_signal(direction, '43111', 12))

    def test_committed_direction_matches_service_trades(self):
        data = em.load_long_direction(em.PUBLIC_TRADES)
        self.assertEqual(sorted(data['districts']), ['43111', '43112', '43113', '43114'])

    def test_committed_long_horizon_ranges_match_service_trades(self):
        ranges = em.load_long_horizon(em.PUBLIC_TRADES)
        self.assertEqual([h['horizon_months'] for h in ranges['horizons']], [12, 36])

    def test_reference_window_respects_thirty_day_gap(self):
        self.assertEqual(estimator('2026-10-15').context()['reference_end_exclusive'], '2026-09-15')

    def test_no_price_without_history_and_reasons(self):
        with client(estimator) as c:
            cases = {('43114-2', 59.0, 3): (409, 'insufficient_own_history'),
                     ('43111-9', 84.0, 3): (404, 'apartment_not_found'),
                     ('43111-1', 120.0, 3): (409, 'outside_supported_range'),
                     ('43111-1', 84.0, 40): (409, 'outside_supported_range')}
            for (apt, area, floor), (status, code) in cases.items():
                r = c.post('/api/v1/ensemble/predictions', json={'apartment_id': apt, 'area': area, 'floor': floor})
                self.assertEqual((r.status_code, r.json()['detail']['code']), (status, code), apt)
                self.assertNotIn('predicted_price', r.json())

    def test_invalid_input_is_422_without_echo(self):
        with client(estimator) as c:
            r = c.post('/api/v1/ensemble/predictions',
                       json={'apartment_id': '43111-1', 'area': 84, 'floor': 3, 'token': 'secret'})
            self.assertEqual(r.status_code, 422)
            self.assertNotIn('secret', r.text)
            self.assertEqual(c.post('/api/v1/ensemble/predictions',
                                    json={'apartment_id': '11110-1', 'area': 84, 'floor': 3}).status_code, 422)

    def test_load_failure_is_503(self):
        def broken():
            raise ValueError('digest')
        with client(broken) as c:
            self.assertEqual(c.get('/api/v1/ensemble/model').status_code, 503)
            r = c.post('/api/v1/ensemble/predictions', json={'apartment_id': '43111-1', 'area': 84, 'floor': 3})
            self.assertEqual((r.status_code, r.json()['detail']['code']), (503, 'ensemble_unavailable'))

    def test_concurrent_requests_agree(self):
        with client(estimator) as c:
            def call(_):
                return c.post('/api/v1/ensemble/predictions',
                              json={'apartment_id': '43111-1', 'area': 84.0, 'floor': 7}).json()['predicted_price']
            with ThreadPoolExecutor(8) as pool:
                prices = list(pool.map(call, range(24)))
        self.assertEqual(len(set(prices)), 1)

    def test_search_marks_predictable_complexes(self):
        catalog = {'catalog_version': 't', 'items': [
            {'apartment_id': '43111-1', 'region_code': '43111', 'district_name': '상당구', 'name': '가람',
             'display_name': '가람', 'dong_name': '영동', 'built_year': 2010},
            {'apartment_id': '43114-2', 'region_code': '43114', 'district_name': '청원구', 'name': '나래',
             'display_name': '나래', 'dong_name': '율량동', 'built_year': 2010},
            {'apartment_id': '43114-9', 'region_code': '43114', 'district_name': '청원구', 'name': '없음',
             'display_name': '없음', 'dong_name': '율량동', 'built_year': 2010}]}
        e = em.EnsembleEstimator(bundle(), trades(), POLICY, today=lambda: pd.Timestamp('2026-11-12'), catalog=catalog)
        app = create_app()
        em.register_ensemble(app, loader=lambda: e)
        with TestClient(app) as c:
            page = c.get('/api/v1/ensemble/apartments', params={'q': '청원구'}).json()
            self.assertEqual(page['total'], 1)  # unknown complexes are not listed
            self.assertEqual(page['items'][0]['apartment_id'], '43114-2')
            self.assertFalse(page['items'][0]['prediction_available'])
            first = c.get('/api/v1/ensemble/apartments', params={'q': '상당구 영동'}).json()['items'][0]
            self.assertTrue(first['prediction_available'])
            self.assertGreaterEqual(first['recent_trades'], 3)
            self.assertEqual(c.get('/api/v1/ensemble/apartments', params={'limit': 101}).status_code, 422)

    def test_configurations(self):
        with client(estimator) as c:
            body = c.get('/api/v1/ensemble/apartments/43111-1/configurations').json()
            self.assertEqual(body['areas'], [{'area': 84.0, 'floors': [5]}])
            self.assertFalse(body['complete_inventory'])
            self.assertEqual(c.get('/api/v1/ensemble/apartments/43111-99/configurations').status_code, 404)
            self.assertEqual(c.get('/api/v1/ensemble/apartments/11110-1/configurations').status_code, 422)

    def test_status(self):
        with client(estimator) as c:
            body = c.get('/api/v1/ensemble/model').json()
        self.assertEqual(body['region_codes'], ['43111', '43114'])
        self.assertEqual(body['adoption_status'], 'pending_provisional_evaluation')

    def test_rejects_unexpected_bundle_and_future_data(self):
        wrong = bundle()
        wrong['version'] = 'other'
        with self.assertRaises(ValueError):
            em.EnsembleEstimator(wrong, trades(), POLICY)
        late = trades()
        late.loc[0, 'date'] = pd.Timestamp('2026-10-02')
        with self.assertRaises(ValueError):
            em.EnsembleEstimator(bundle(), late, POLICY)

    def test_loader_checks_digest_before_deserializing(self):
        with tempfile.TemporaryDirectory() as folder:
            fake = Path(folder) / 'model.joblib'
            fake.write_bytes(b'not a model')
            with self.assertRaisesRegex(ValueError, 'digest'):
                em.load_ensemble(bundle_path=fake)

    def test_committed_policy_matches_locked_plan(self):
        policy = json.loads(em.POLICY.read_text())
        lock = json.loads((em.public.REPORT / 'plan_lock.json').read_text())
        training = json.loads((em.public.REPORT / 'training.json').read_text())
        self.assertEqual(policy['plan_sha256'], lock['plan_sha256'])
        self.assertEqual(policy['source_bundle_sha256'], training['bundle_sha256'])
        self.assertEqual(policy['model_module'], 'cheongju_public_candidate_20261112')
        self.assertFalse(policy['restricted_location_inputs_used'])
        self.assertEqual(set(policy['inputs_sha256']), {'trades_cheongju.csv', 'cheongju_kapt_facts_20261112.csv'})
        old = json.loads((em.ROOT / 'backend/ensemble_policy_20261112.json').read_text())
        self.assertEqual(old['plan_sha256'], json.loads((em.candidate.REPORT / 'plan_lock.json').read_text())['plan_sha256'])


if __name__ == '__main__':
    unittest.main()
