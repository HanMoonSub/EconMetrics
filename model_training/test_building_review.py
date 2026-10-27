from contextlib import redirect_stdout
from copy import deepcopy
import csv
import io
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from unittest.mock import patch

from collect_building_snapshot import collect_parcel, parse_page, request, validate_identity
from match_kapt_complexes import ROOT, default_source
from review_building_registers import load_snapshot, review

PARAMS = dict(sigunguCd='43113', bjdongCd='11500', platGbCd='0', bun='1603', ji='0000')
TARGET = dict(id='example', **PARAMS)


def page(rows, total, page_no=1):
    return json.dumps({'response': {'header': {'resultCode': '00'}, 'body': {
        'items': {'item': rows}, 'totalCount': total, 'pageNo': page_no, 'numOfRows': 100}}})


def row(pk):
    return dict(mgmBldrgstPk=pk, **PARAMS)


def read_csv(path):
    with path.open(encoding='utf-8-sig', newline='') as handle:
        return list(csv.DictReader(handle))


class BuildingReviewTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.temp.name)
        cls.snapshot = ROOT / 'data/external/building_review_20261027'
        cls.targets = ROOT / 'data/reviews/building_review_targets_20261027.json'
        cls.rules = ROOT / 'data/reviews/building_identity_rules_20261027.json'
        with redirect_stdout(io.StringIO()):
            cls.summary = review(default_source(), cls.snapshot, cls.targets, cls.rules, cls.path / 'review')

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def test_official_groups_exclude_commercial_and_ancillary_buildings(self):
        groups = {g['id']: g for g in read_csv(self.path / 'review/physical_groups.csv')}
        self.assertEqual((groups['shilla_1985']['households'], groups['shilla_rental_1991']['households']), ('180', '97'))
        self.assertEqual((groups['biha_phase1']['households'], groups['biha_phase2']['households']), ('418', '110'))
        self.assertEqual((groups['biha_phase1']['residential_buildings'], groups['biha_phase2']['residential_buildings']), ('6', '2'))
        self.assertEqual(groups['biha_phase2']['top_floor'], '24')

    def test_source_conflicts_remain_blank_and_original_prices_preserved(self):
        self.assertEqual(self.summary['trade_status_counts'], {'verified_physical_group': 63, 'review_source_conflict': 5})
        source = {r['source_csv_row']: r for r in read_csv(default_source())}
        rows = read_csv(self.path / 'review/trade_register_review.csv')
        self.assertEqual(len(rows), 68)
        for actual in rows:
            original = source[actual['source_csv_row']]
            self.assertEqual(original, {k: actual[k] for k in original})
            if actual['aptSeq'] == '43113-51':
                self.assertEqual(actual['building_review_status'], 'review_source_conflict')
                self.assertEqual(actual['building_group_households'], '')
                self.assertTrue(actual['building_review_issues'])
        self.assertFalse(self.summary['kapt_mapping_changed'])

    def test_modified_evidence_rejected(self):
        copied = self.path / 'tampered'
        shutil.copytree(self.snapshot, copied)
        file = next((copied / 'responses').glob('*/getBrTitleInfo/page1.json'))
        file.write_text(file.read_text() + ' ')
        with self.assertRaisesRegex(ValueError, 'evidence file changed'):
            load_snapshot(copied, self.targets)

    def test_api_errors_empty_and_single_items(self):
        for text in ['{"response":{"header":{"resultCode":"30"}}}',
                     '<OpenAPI_ServiceResponse><returnReasonCode>20</returnReasonCode></OpenAPI_ServiceResponse>',
                     '<html>HTTP 200 but not data</html>', '[]']:
            with self.assertRaises(ValueError):
                parse_page(text)
        self.assertEqual(parse_page(page([], 0))[1], [])
        self.assertEqual(parse_page(page(row('one'), 1))[1], [row('one')])

    def test_parcel_mismatch_rejected(self):
        wrong = row('wrong')
        wrong['ji'] = '0001'
        with self.assertRaisesRegex(ValueError, 'parcel differs'):
            validate_identity([wrong], PARAMS)

    def test_pagination_completeness_and_no_network_on_replay(self):
        rows = [row(str(i)) for i in range(101)]
        calls = []
        def fetch(op, params):
            calls.append(params['pageNo'])
            text = page(rows[:100] if params['pageNo'] == 1 else rows[100:], 101, params['pageNo'])
            body, items = parse_page(text)
            return text, body, items
        out = self.path / 'pagination'
        result, files = collect_parcel(TARGET, 'getBrTitleInfo', out, fetch, 0)
        self.assertEqual((len(result), len(files), calls), (101, 2, [1, 2]))
        def forbidden(*args):
            raise AssertionError('Cached replay must not use API')
        self.assertEqual(collect_parcel(TARGET, 'getBrTitleInfo', out, forbidden, 0)[0], rows)

    def test_incomplete_or_duplicate_pages_rejected(self):
        for variant in ('empty', 'duplicate', 'total_changed'):
            def fetch(op, params):
                n = params['pageNo']
                items = [row(str(i)) for i in range(100)] if n == 1 else ([] if variant == 'empty' else [row('0')])
                text = page(items, 102 if n == 2 and variant == 'total_changed' else 101, n)
                body, items = parse_page(text)
                return text, body, items
            with self.assertRaises(ValueError):
                collect_parcel(TARGET, 'getBrTitleInfo', self.path / variant, fetch, 0)

    def test_echoed_credentials_redacted_before_response_is_saved(self):
        secret = 'test_private_api_key'
        text = page([{**row('one'), 'echo': secret}], 1)
        class Response:
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self): return text.encode()
        with patch('urllib.request.urlopen', return_value=Response()):
            raw, body, items = request('getBrTitleInfo', {}, secret, None)
        self.assertNotIn(secret, raw)
        self.assertEqual(items[0]['echo'], '[REDACTED]')


if __name__ == '__main__':
    unittest.main()
