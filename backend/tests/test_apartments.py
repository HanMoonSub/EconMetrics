"""Selection, historical-only support, and fail-closed inventory loading."""
import csv
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient
import numpy as np

from backend.apartment_catalog import ApartmentCatalog, CATALOG_FILE, MANIFEST_FILE, TRADES_FILE
from backend.main import create_app


class ApartmentApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_app()
        cls.context = TestClient(cls.app)
        cls.client = cls.context.__enter__()
        cls.catalog = cls.app.state.apartment_catalog
        assert cls.catalog is not None

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)

    def test_real_inventory_pagination_and_search_exclude_six_held_ids(self):
        first = self.client.get('/apartments', params={'limit': 100}).json()
        second = self.client.get('/apartments', params={'limit': 100, 'offset': 100}).json()
        self.assertEqual((first['total'], len(first['items']), len(second['items'])), (183, 100, 83))
        ids = {item['apartment_id'] for item in first['items'] + second['items']}
        held = {key for key, item in self.catalog.items.items() if item['selection_status'] == 'review_required'}
        self.assertEqual(len(ids), 183)
        self.assertFalse(ids & held)
        name = first['items'][0]['name']
        found = self.client.get('/apartments', params={'q': name}).json()['items']
        self.assertTrue(found)
        self.assertTrue(all(name in item['name'] or name in item['dong_name'] for item in found))
        self.assertFalse(first['experimental_price_available'])

    def test_all_selectable_history_counts_match_full_filter_for_every_supported_day(self):
        with TRADES_FILE.open(encoding='utf-8-sig') as handle:
            rows = [r for r in csv.DictReader(handle) if r['contract_date'] < '2026-04-01']
        ids = np.array([r['aptSeq'] for r in rows])
        dates = np.array([date.fromisoformat(r['contract_date']).toordinal() for r in rows])
        checked = 0
        for identifier, item in self.catalog.items.items():
            if item['selection_status'] != 'selectable':
                continue
            for offset in range(61):
                day = date(2026, 5, 1) + timedelta(days=offset)
                expected = int(((ids == identifier) & (dates >= day.toordinal() - 365)
                                & (dates < day.toordinal() - 30)).sum())
                result = self.catalog.history_support(identifier, day)
                self.assertEqual(result['own_trade_rows'], expected)
                self.assertEqual(result['history_status'], 'history_available' if expected >= 3 else
                                 'no_recent_history' if expected == 0 else 'limited_history')
                self.assertEqual(result['same_complex_minimum_met'], expected >= 3)
                self.assertFalse(result['experimental_price_available'])
                self.assertNotIn('predicted_price', result)
                checked += 1
        self.assertEqual(checked, 11163)

    def test_http_support_for_every_selectable_id_agrees_with_local_lookup(self):
        for identifier, item in self.catalog.items.items():
            if item['selection_status'] != 'selectable':
                continue
            response = self.client.get(f'/apartments/{identifier}/history-support', params={'as_of_date': '2026-06-30'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), self.catalog.history_support(identifier, date(2026, 6, 30)))

    def test_unknown_held_invalid_date_and_bad_queries_are_not_zero_history(self):
        for identifier, item in self.catalog.items.items():
            if item['selection_status'] == 'review_required':
                response = self.client.get(f'/apartments/{identifier}/history-support', params={'as_of_date': '2026-05-01'})
                self.assertEqual(response.status_code, 409)
                self.assertNotIn('own_trade_rows', response.text)
        response = self.client.get('/apartments/43113-999999999/history-support', params={'as_of_date': '2026-05-01'})
        self.assertEqual(response.status_code, 404)
        identifier = next(key for key, item in self.catalog.items.items() if item['selection_status'] == 'selectable')
        for value in ['2026-04-30', '2026-07-01', '2026-11-02', '2026-05-99', 'private-marker']:
            response = self.client.get(f'/apartments/{identifier}/history-support', params={'as_of_date': value})
            self.assertEqual(response.status_code, 422)
            self.assertNotIn(value, response.text)
            self.assertNotIn('own_trade_rows', response.text)
        for params in [{'limit': 101}, {'limit': 0}, {'offset': -1}, {'q': 'x' * 81}]:
            self.assertEqual(self.client.get('/apartments', params=params).status_code, 422)


class ApartmentCatalogFailureTests(unittest.TestCase):
    def test_missing_or_changed_catalog_is_503_while_existing_prediction_stays_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / 'private-marker.json'
            for contents in [None, b'not-a-catalog', CATALOG_FILE.read_bytes() + b' ']:
                if contents is not None:
                    broken.write_bytes(contents)
                with TestClient(create_app(catalog_path=broken)) as client:
                    self.assertEqual(client.get('/health').status_code, 200)
                    response = client.get('/apartments')
                    self.assertEqual(response.status_code, 503)
                    self.assertNotIn('private-marker', response.text)
                    self.assertEqual(client.get('/apartments/43113-1/history-support', params={'as_of_date': '2026-05-01'}).status_code, 503)
                    self.assertEqual(client.post('/predict', json={'area': 84.5, 'floor': 10, 'built_year': 2015}).status_code, 200)

    def test_reference_and_catalog_schema_tampering_fail_even_with_recomputed_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp); manifest = json.loads(MANIFEST_FILE.read_text())
            data = json.loads(CATALOG_FILE.read_text())
            for mutation in ['duplicate_id', 'extra_field', 'select_held']:
                changed = json.loads(json.dumps(data))
                if mutation == 'duplicate_id':
                    changed['items'].append(changed['items'][0])
                elif mutation == 'extra_field':
                    changed['items'][0]['unreviewed_attribute'] = 'private-marker'
                else:
                    item = next(i for i in changed['items'] if i['selection_status'] == 'review_required')
                    item['selection_status'] = 'selectable'
                payload = json.dumps(changed).encode()
                (folder / 'catalog.json').write_bytes(payload)
                (folder / 'manifest.json').write_text(json.dumps({**manifest, 'catalog_sha256': hashlib.sha256(payload).hexdigest()}))
                with self.subTest(mutation=mutation), self.assertRaises(ValueError):
                    ApartmentCatalog(folder / 'catalog.json', folder / 'manifest.json', TRADES_FILE)
            (folder / 'trades.csv').write_bytes(TRADES_FILE.read_bytes() + b' ')
            with self.assertRaises(ValueError):
                ApartmentCatalog(CATALOG_FILE, MANIFEST_FILE, folder / 'trades.csv')


if __name__ == '__main__':
    unittest.main()
