"""Input review invariants and HTTP integration; never fit or score a model."""
from collections import defaultdict
from copy import deepcopy
from datetime import date, timedelta
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.main import create_app
from backend.model_input_contract import (PreparedInputReview, DEFAULT_REVIEW_DIR,
    rules, classify_row, review_rows, today_seoul)


class ModelInputRulesTests(unittest.TestCase):
    def setUp(self):
        self.policy, self.items = rules()
        self.identifier = next(key for key, item in self.items.items()
                               if key not in self.policy['scope']['known_conflict_ids']
                               and item['selection_status'] == 'selectable')
        self.item = self.items[self.identifier]
        self.row = {'source_csv_row': '2', 'aptSeq': self.identifier, 'sggCd': '43113',
                    'umdCd': self.item['dong_code'][5:], 'built_year': str(self.item['built_year']),
                    'area': '84.5', 'floor': '10', 'contract_date': '2026-06-01',
                    'source_month': '202606', 'identical_raw_row_flag': '0', 'cdealType': '', 'cdealDay': ''}

    def synthetic_review(self):
        review = PreparedInputReview.__new__(PreparedInputReview)
        review.policy, review.items = self.policy, self.items
        review.record = {'dataset_id': 'a' * 32, 'available_from_date': '2026-11-04',
                         'source_months': ['202511', '202512'] + [f'2026{number:02d}' for number in range(1, 11)],
                         'selection': {'as_of': '2026-11-05'}, 'summary': {'quarantined_rows': 0}}
        day = date(2026, 11, 5); lower, upper = day - timedelta(days=365), day - timedelta(days=30)
        review.dates = defaultdict(list, {self.identifier: sorted([lower, upper - timedelta(days=1),
                                              upper - timedelta(days=2), lower - timedelta(days=1), upper])})
        request = {'region_code': '43113', 'apartment_id': self.identifier, 'as_of_date': day.isoformat(),
                   'area': 84.5, 'floor': 10, 'built_year': self.item['built_year']}
        return review, request

    def test_valid_row_and_decimal_boundaries_are_not_quarantined(self):
        for area in ('84.5', '14.98', '239.3692'):
            self.assertEqual(classify_row({**self.row, 'area': area}, self.policy, self.items), [])

    def test_source_identity_conflict_duplicate_and_bounds_are_separate_reasons(self):
        cases = [('aptSeq', '43113-999999', 'unknown_apartment'),
                 ('aptSeq', '43113-51', 'known_identity_source_conflict'),
                 ('umdCd', '99999', 'catalog_dong_mismatch'),
                 ('built_year', '1980', 'reported_year_mismatch'),
                 ('identical_raw_row_flag', '1', 'identical_rows_require_review'),
                 ('area', '500', 'outside_training_area'),
                 ('cdealType', 'O', 'cancelled_row_in_clean_source')]
        for field, value, reason in cases:
            with self.subTest(field=field):
                self.assertIn(reason, classify_row({**self.row, field: value}, self.policy, self.items))

    def test_review_preserves_all_decisions_and_never_returns_prices(self):
        rows = [self.row, {**self.row, 'source_csv_row': '3', 'identical_raw_row_flag': '1'}]
        summary, reference, decisions = review_rows(rows, self.policy, self.items)
        self.assertEqual((summary['clean_rows'], summary['admitted_reference_rows'], summary['quarantined_rows']), (2, 1, 1))
        self.assertEqual(len(decisions), 2)
        self.assertEqual(set(reference[0]), {'apartment_id', 'contract_date'})

    def test_source_line_collision_is_not_merged(self):
        with self.assertRaises(ValueError):
            review_rows([self.row, self.row], self.policy, self.items)

    def test_reference_lower_inclusive_upper_strict_and_no_price(self):
        review, request = self.synthetic_review()
        with patch('backend.model_input_contract.today_seoul', return_value=date(2026, 11, 5)):
            result = review.check(request)
        self.assertEqual(result['own_trade_rows'], 3)
        self.assertTrue(result['input_checks_passed'])
        self.assertFalse(result['candidate_price_available'])
        self.assertFalse(result['serving_approved'])
        self.assertNotIn('predicted_price', result)

    def test_unavailable_unselected_or_missing_month_never_becomes_zero_history(self):
        for change, reason in [('unavailable', 'snapshot_unavailable_on_requested_date'),
                               ('selection', 'dataset_selection_pending'), ('month', 'reference_months_missing')]:
            review, request = self.synthetic_review()
            if change == 'unavailable': review.record['available_from_date'] = '2026-11-06'
            elif change == 'selection': review.record['selection'] = None
            else: review.record['source_months'].remove('202610')
            with self.subTest(change=change), patch('backend.model_input_contract.today_seoul', return_value=date(2026, 11, 5)):
                result = review.check(request)
                self.assertIn(reason, result['blocking_reasons'])
                self.assertIsNone(result['own_trade_rows'])

    def test_two_rows_is_insufficient_and_identity_failure_has_unknown_support(self):
        review, request = self.synthetic_review()
        review.dates[self.identifier] = review.dates[self.identifier][1:3]
        with patch('backend.model_input_contract.today_seoul', return_value=date(2026, 11, 5)):
            result = review.check(request)
            self.assertEqual(result['own_trade_rows'], 2)
            self.assertIn('insufficient_own_history', result['blocking_reasons'])
            unknown = review.check({**request, 'apartment_id': '43113-999999'})
        self.assertIsNone(unknown['own_trade_rows'])

    def test_schema_future_dates_extra_labels_and_boolean_physical_values(self):
        review, request = self.synthetic_review()
        with patch('backend.model_input_contract.today_seoul', return_value=date(2026, 11, 5)):
            for changed in [{**request, 'actual_price': 1}, {**request, 'as_of_date': '2026-11-06'},
                            {**request, 'as_of_date': '20261105'}]:
                with self.assertRaises(ValueError): review.check(changed)
            self.assertIn('invalid_area', review.check({**request, 'area': True})['blocking_reasons'])

    def test_actual_inventory_recomputed_from_source_and_cannot_be_forged_by_marker_alone(self):
        if not (DEFAULT_REVIEW_DIR / 'COMMITTED.json').is_file():
            self.skipTest('Local ignored review artifact is required for this integration check')
        PreparedInputReview()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            original = json.loads((DEFAULT_REVIEW_DIR / 'inventory.json').read_text())
            for mutation in ['summary', 'dates', 'missing_binding']:
                record = deepcopy(original)
                if mutation == 'summary': record['summary']['admitted_reference_rows'] += 1
                elif mutation == 'dates': record['reference_dates'].pop()
                else:
                    key = next(key for key in record['inputs_sha256'] if key.endswith('.xml'))
                    del record['inputs_sha256'][key]
                content = json.dumps(record).encode()
                (folder / 'inventory.json').write_bytes(content)
                (folder / 'COMMITTED.json').write_text(json.dumps({'inventory_sha256': hashlib.sha256(content).hexdigest()}))
                with self.subTest(mutation=mutation), self.assertRaises(ValueError): PreparedInputReview(folder)


class ModelInputHttpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # HTTP contract tests also run in a fresh clone without local snapshots.
        review = PreparedInputReview.__new__(PreparedInputReview)
        review.policy, review.items = rules()
        review.record = {'dataset_id': 'a' * 32,
                         'available_from_date': (today_seoul() + timedelta(days=1)).isoformat(),
                         'source_months': ['202401'], 'selection': None,
                         'summary': {'quarantined_rows': 0}}
        review.dates = defaultdict(list)
        with patch('backend.main.PreparedInputReview', return_value=review):
            cls.application = create_app(input_review_dir=DEFAULT_REVIEW_DIR)
            cls.context = TestClient(cls.application)
            cls.client = cls.context.__enter__()
        assert cls.application.state.input_review is not None
        review = cls.application.state.input_review
        identifier = next(key for key in review.items if key not in review.policy['scope']['known_conflict_ids'])
        cls.body = {'region_code': '43113', 'apartment_id': identifier,
                    'as_of_date': today_seoul().isoformat(), 'area': 84.5, 'floor': 10,
                    'built_year': review.items[identifier]['built_year']}

    @classmethod
    def tearDownClass(cls):
        cls.context.__exit__(None, None, None)

    def test_pending_review_returns_no_price_or_paths(self):
        response = self.client.post('/model-inputs/check', json=self.body)
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertIn('dataset_selection_pending', data['blocking_reasons'])
        self.assertIsNone(data['own_trade_rows'])
        self.assertFalse(data['candidate_price_available'])
        for forbidden in ['predicted_price', 'price_manwon', '.work/', '/Users/', 'inputs_sha256', 'reference_dates']:
            self.assertNotIn(forbidden, response.text)

    def test_input_rejections_do_not_echo_extra_values_or_credentials(self):
        for change in [{'area': True}, {'area': '84.5'}, {'floor': 1.5}, {'built_year': None},
                       {'serviceKey': 'private-marker'}, {'actual_price': 1}, {'own_trade_rows': 99},
                       {'as_of_date': 'private-marker'}, {'as_of_date': '2026-02-30'}]:
            response = self.client.post('/model-inputs/check', json={**self.body, **change})
            self.assertEqual(response.status_code, 422)
            self.assertNotIn('private-marker', response.text)
            self.assertNotIn('serviceKey', response.text)

    def test_unknown_id_returns_reason_without_inventing_zero_history(self):
        response = self.client.post('/model-inputs/check', json={**self.body, 'apartment_id': '43113-999999'})
        self.assertEqual(response.status_code, 200)
        self.assertIn('unknown_apartment', response.json()['blocking_reasons'])
        self.assertIsNone(response.json()['own_trade_rows'])

    def test_missing_review_does_not_break_existing_price_api(self):
        with tempfile.TemporaryDirectory() as tmp, TestClient(create_app(input_review_dir=Path(tmp) / 'private-marker')) as client:
            response = client.post('/model-inputs/check', json=self.body)
            self.assertEqual(response.status_code, 503)
            self.assertNotIn('private-marker', response.text)
            self.assertEqual(client.get('/health').status_code, 200)
            self.assertEqual(client.post('/predict', json={'area': 84.5, 'floor': 10, 'built_year': 2015}).status_code, 200)


if __name__ == '__main__':
    unittest.main()
