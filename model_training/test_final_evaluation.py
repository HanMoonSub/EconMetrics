"""Fictional XML, targets and models only. Never contacts the data service."""
import copy
import csv
from datetime import date, datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET
from zoneinfo import ZoneInfo

import numpy as np

from candidate_scope_policy import POLICY, file_digest
from compare_public_features import ROOT
from final_evaluation_core import normalize, score
from final_evaluation_snapshot import prepare_snapshot, snapshot_hashes
import run_final_evaluation as runner

POLICY_DATA = json.loads((ROOT / POLICY).read_text())
FUTURE = datetime(2026, 11, 30, 10, tzinfo=ZoneInfo('Asia/Seoul'))


def raw_trade(index=0, **changes):
    row = dict(cdealType='', cdealDay='', excluUseAr='80', floor=str(index % 12 + 1), buildYear='2000',
               dealAmount='9,500', dealYear='2026', dealMonth='10', dealDay=str(index % 28 + 1),
               sggCd='43113', umdCd='10000', aptSeq='43113-' + str(900000 + index % 20),
               source_month='202610', collected_at='2026-11-30T09:00:00+09:00')
    row.update(changes)
    return row


def fixture(folder, rows):
    folder = Path(folder); (folder / 'raw_xml').mkdir(parents=True)
    fields = sorted(set(raw_trade()) | set().union(*(set(row) for row in rows)))
    with (folder / 'apt_trade_heungdeok_raw.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=fields); writer.writeheader(); writer.writerows(rows)
    with (folder / 'monthly_summary.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.DictWriter(stream, fieldnames=['month', 'api_total', 'collected_count', 'status', 'error'])
        writer.writeheader(); writer.writerow(dict(month='202610', api_total=len(rows), collected_count=len(rows), status='성공', error=''))
    manifest = dict(mode='api', region_code='43113', start_month='202610', end_month='202610',
                    complete=True, rows=len(rows), raw_csv='apt_trade_heungdeok_raw.csv', access_denied=False,
                    attempted_months=1, requested_months=1, generated_at=FUTURE.isoformat())
    (folder / 'collection_manifest.json').write_text(json.dumps(manifest))
    for offset in range(max(1, (len(rows) + 999) // 1000)):
        xml = ET.Element('response'); head = ET.SubElement(xml, 'header')
        ET.SubElement(head, 'resultCode').text = '000'; body = ET.SubElement(xml, 'body')
        for key, value in [('pageNo', offset + 1), ('numOfRows', 1000), ('totalCount', len(rows))]:
            ET.SubElement(body, key).text = str(value)
        items = ET.SubElement(body, 'items')
        for row in rows[offset * 1000:(offset + 1) * 1000]:
            item = ET.SubElement(items, 'item')
            for key, value in row.items():
                if key not in {'source_month', 'collected_at'}: ET.SubElement(item, key).text = value
        (folder / 'raw_xml' / f'202610_page{offset + 1}.xml').write_bytes(ET.tostring(xml))


class FixturePolicy:
    def __init__(self):
        self.policy = copy.deepcopy(POLICY_DATA)
        self.items = {'43113-' + str(900000 + i): {'dong_code': '4311310000'} for i in range(20)}
    def assess(self, request):
        reasons = []
        if request['apartment_id'] not in self.items: reasons.append('unknown_apartment')
        if request['floor'] < 1: reasons.append('outside_training_floor')
        return {'research_scope_eligible': not reasons, 'blocking_reasons': reasons,
                'warnings': [], 'own_trade_rows': None if reasons else 4, 'candidate_price_available': False}


class FixtureCandidate:
    def __init__(self): self.policy = FixturePolicy(); self.received = []
    def predict_research(self, requests):
        self.received = copy.deepcopy(requests)
        return [{'scope': self.policy.assess(r), 'candidate_price_available': False, 'research_only': True,
                 'research_prediction_manwon': 9500. if self.policy.assess(r)['research_scope_eligible'] else None}
                for r in requests]


class FinalEvaluationTests(unittest.TestCase):
    def prepared(self, rows): return normalize(rows, POLICY_DATA)
    def scored(self, rows, candidate=None, synthetic=True):
        observations, accounting = self.prepared(rows)
        return score(observations, candidate or FixtureCandidate(), lambda requests: [10000.] * len(requests), accounting, synthetic)

    def test_clean_and_both_cancellation_markers_are_accounted(self):
        obs, info = self.prepared([raw_trade(), raw_trade(1, cdealType='O'), raw_trade(2, cdealDay='20261101')])
        self.assertEqual((len(obs), info['raw_rows'], info['cancelled_rows']), (1, 3, 2))

    def test_identical_rows_are_retained_flagged_and_block_manual_promotion(self):
        result = self.scored([raw_trade(), raw_trade()])
        self.assertEqual(result['accounting']['identical_clean_rows_flagged'], 2)
        self.assertEqual(result['eligible_rows'], 2)
        self.assertEqual(result['accounting']['rows_deduplicated'], 0)
        self.assertIn('identical_rows_require_review', result['data_review_reasons'])

    def test_private_derived_or_unknown_input_columns_rejected(self):
        for key in ('entrance_x', 'price_manwon', 'source_csv_row'):
            with self.subTest(key=key), self.assertRaises(ValueError): self.prepared([raw_trade(**{key: '1'})])

    def test_invalid_source_dates_values_or_region_are_not_silently_dropped(self):
        for changes in ({'dealMonth':'9'}, {'dealDay':'32'}, {'sggCd':'other'}, {'dealAmount':'NaN'},
                        {'dealAmount':'1e999'}, {'dealAmount':'not-a-price'}, {'floor':'1.5'}, {'buildYear':'2027'}, {'aptSeq':''}):
            with self.subTest(changes=changes), self.assertRaises(ValueError): self.prepared([raw_trade(**changes)])

    def test_retrieval_timestamps_must_be_eligible_and_aware(self):
        for stamp in ('2026-11-29T09:00:00+09:00', '2026-11-30T09:00:00', '2026-11-30T00:00:00+00:00'):
            with self.subTest(stamp=stamp), self.assertRaises(ValueError): self.prepared([raw_trade(collected_at=stamp)])

    def test_exact_request_fields_only_are_sent_to_models(self):
        candidate = FixtureCandidate(); result = self.scored([raw_trade()], candidate)
        self.assertEqual(set(candidate.received[0]), {'region_code','apartment_id','as_of_date','area','floor','built_year'})
        self.assertNotIn('actual_manwon', candidate.received[0])
        self.assertEqual(result['paired_same_row_results']['candidate']['mae_manwon'], 0.)

    def test_changing_labels_does_not_change_model_requests(self):
        candidate = FixtureCandidate(); self.scored([raw_trade()], candidate); before = candidate.received
        self.scored([raw_trade(dealAmount='15000')], candidate)
        self.assertEqual(before, candidate.received)

    def test_excluded_rows_remain_in_denominator_and_per_id_report(self):
        result = self.scored([raw_trade(), raw_trade(1, aptSeq='43113-fixture-unknown'), raw_trade(2, floor='-1')])
        self.assertEqual((result['eligible_rows'], result['excluded_rows']), (1, 2))
        self.assertEqual(result['eligible_fraction_of_clean_rows'], 1 / 3)
        self.assertEqual(sum(x['rows'] for x in result['excluded_id_results']), 2)

    def test_baseline_receives_identical_eligible_rows_in_original_order(self):
        observations, info = self.prepared([raw_trade(), raw_trade(1, floor='0'), raw_trade(2)])
        received = []
        def baseline(requests): received.extend(requests); return [10000.] * len(requests)
        result = score(observations, FixtureCandidate(), baseline, info, True)
        self.assertEqual([r['floor'] for r in received], [1, 3])
        self.assertEqual(result['paired_same_row_results']['candidate']['rows'], result['paired_same_row_results']['baseline']['rows'])

    def test_aggregate_arithmetic_matches_independent_manual_calculation(self):
        result = self.scored([raw_trade(dealAmount='9000'), raw_trade(1, dealAmount='11000')])
        paired = result['paired_same_row_results']
        self.assertEqual(paired['candidate']['mae_manwon'], (500 + 1500) / 2)
        self.assertEqual(paired['candidate']['within_10_percent_count'], 1)
        self.assertEqual(paired['baseline']['mae_manwon'], 1000)

    def test_truncated_or_invalid_predictions_fail_instead_of_changing_cohort(self):
        observations, info = self.prepared([raw_trade()]); candidate = FixtureCandidate()
        with patch.object(candidate, 'predict_research', return_value=[]):
            with self.assertRaises(ValueError): score(observations, candidate, lambda r: [10000.], info)
        with self.assertRaises(ValueError): score(observations, candidate, lambda r: [float('nan')], info)

    def test_synthetic_passing_screen_never_qualifies_or_activates_prices(self):
        result = self.scored([raw_trade(i) for i in range(100)])
        self.assertTrue(result['research_screen']['meets_research_screen'])
        self.assertFalse(result['qualifies_for_manual_review']); self.assertFalse(result['candidate_prices_enabled'])

    def test_catalog_dong_disagreement_requires_review(self):
        result = self.scored([raw_trade(umdCd='10001')])
        self.assertEqual(result['catalog_dong_disagreement_rows'], 1)
        self.assertIn('catalog_dong_disagreement_requires_review', result['data_review_reasons'])

    def test_zero_rows_and_all_cancelled_are_insufficient_not_api_failure(self):
        for rows in ([], [raw_trade(cdealType='O')]):
            result = self.scored(rows)
            self.assertIsNone(result['paired_same_row_results'])
            self.assertFalse(result['research_screen']['meets_research_screen'])

    def test_valid_two_page_snapshot_matches_xml_csv_and_totals(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture(folder, [raw_trade(i) for i in range(1001)])
            obs, info, evidence = prepare_snapshot(folder, POLICY_DATA, FUTURE.date())
            self.assertEqual(len(obs), 1001); self.assertEqual(len(evidence['xml_pages_sha256']), 2)

    def test_zero_source_snapshot_is_explicitly_complete(self):
        with tempfile.TemporaryDirectory() as folder:
            fixture(folder, [])
            obs, info, _ = prepare_snapshot(folder, POLICY_DATA, FUTURE.date())
            self.assertEqual(obs, []); self.assertEqual(info['raw_rows'], 0)

    def test_missing_page_bad_result_code_or_page_header_rejected(self):
        for problem in ('missing', 'result', 'page'):
            with self.subTest(problem=problem), tempfile.TemporaryDirectory() as folder:
                fixture(folder, [raw_trade()]); path = Path(folder) / 'raw_xml/202610_page1.xml'
                if problem == 'missing': path.unlink()
                else:
                    xml = ET.fromstring(path.read_bytes())
                    xml.find('.//resultCode' if problem == 'result' else './/pageNo').text = '99'
                    path.write_bytes(ET.tostring(xml))
                with self.assertRaises(ValueError): prepare_snapshot(folder, POLICY_DATA, FUTURE.date())

    def test_changed_csv_and_future_retrieval_records_rejected(self):
        for problem in ('csv', 'future'):
            with tempfile.TemporaryDirectory() as folder:
                fixture(folder, [raw_trade()]); path = Path(folder)
                if problem == 'csv':
                    csv_path = path / 'apt_trade_heungdeok_raw.csv'
                    csv_path.write_text(csv_path.read_text(encoding='utf-8-sig').replace('9,500', '8,500'), encoding='utf-8-sig')
                else:
                    manifest = json.loads((path / 'collection_manifest.json').read_text()); manifest['generated_at'] = '2026-12-01T10:00:00+09:00'
                    (path / 'collection_manifest.json').write_text(json.dumps(manifest))
                with self.assertRaises(ValueError): prepare_snapshot(folder, POLICY_DATA, FUTURE.date())

    def test_before_date_guard_runs_before_models_credentials_or_target_io(self):
        with patch.object(runner, 'now_seoul', return_value=datetime(2026,11,3,tzinfo=ZoneInfo('Asia/Seoul'))), \
             patch.object(runner, 'verify_protocol') as protocol, patch.object(runner, 'models') as models, \
             patch.object(runner.os.environ, 'get') as env, patch.object(runner, 'collect') as network, \
             patch.object(runner, 'snapshot_hashes') as target:
            for operation in (runner.collect_targets, runner.evaluate_targets):
                with self.assertRaises(runner.EvaluationNotReady): operation(ROOT)
            for mock in (protocol, models, env, network, target): mock.assert_not_called()

    def temporary_workflow(self, root):
        for name, value in ((POLICY, POLICY_DATA), (runner.PROTOCOL, {})):
            path = root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text(json.dumps(value))
        path = root / 'backend/model.pkl'; path.parent.mkdir(); path.write_bytes(b'fictional-model-never-loaded')
        candidate = FixtureCandidate(); protocol = {'policy_id': POLICY_DATA['policy_id']}; metadata = {'bundle_sha256': 'fixture-model-digest'}
        return candidate, protocol, metadata

    def test_collection_failure_preserves_target_access_attempt(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); candidate, protocol, metadata = self.temporary_workflow(root)
            with patch.object(runner, 'now_seoul', return_value=FUTURE), patch.object(runner, 'verify_protocol', return_value=protocol), \
                 patch.object(runner, 'models', return_value=(candidate, metadata, None)), patch.dict(runner.os.environ, {'MOLIT_SERVICE_KEY':'fixture-key'}), \
                 patch.object(runner, 'collect', side_effect=RuntimeError('fictional API failure')):
                with self.assertRaises(RuntimeError): runner.collect_targets(root)
            receipt = json.loads((root / runner.RECEIPT).read_text())
            self.assertEqual(receipt['state'], 'collection_failed')
            self.assertFalse(receipt['may_claim_targets_uninspected_after_attempt'])

    def evaluation_fixture(self, root, synthetic=False):
        candidate, protocol, metadata = self.temporary_workflow(root)
        fixture(root / runner.COLLECTION, [raw_trade(i) for i in range(100)])
        receipt = {**runner.binding(root, protocol, metadata), 'state':'collection_complete',
                   'synthetic_fixture':synthetic, 'source_sha256':snapshot_hashes(root / runner.COLLECTION)}
        path = root / runner.RECEIPT; path.parent.mkdir(parents=True); path.write_text(json.dumps(receipt))
        return candidate, protocol, metadata

    def test_complete_workflow_and_same_version_rescore_block(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); candidate, protocol, metadata = self.evaluation_fixture(root)
            with patch.object(runner, 'now_seoul', return_value=FUTURE), patch.object(runner, 'verify_protocol', return_value=protocol), \
                 patch.object(runner, 'models', return_value=(candidate, metadata, lambda r: [10000.] * len(r))):
                result = runner.evaluate_targets(root)
                self.assertTrue(result['final_evaluation_performed']); self.assertFalse(result['candidate_prices_enabled'])
                with patch.object(runner, 'snapshot_hashes') as read_targets:
                    with self.assertRaises(ValueError): runner.evaluate_targets(root)
                    read_targets.assert_not_called()

    def test_changed_snapshot_failure_is_recorded_and_blocks_retry(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); candidate, protocol, metadata = self.evaluation_fixture(root)
            path = root / runner.COLLECTION / 'monthly_summary.csv'; path.write_bytes(path.read_bytes() + b'\n')
            with patch.object(runner, 'now_seoul', return_value=FUTURE), patch.object(runner, 'verify_protocol', return_value=protocol), \
                 patch.object(runner, 'models', return_value=(candidate, metadata, lambda r: [10000.] * len(r))):
                with self.assertRaises(RuntimeError): runner.evaluate_targets(root)
            self.assertEqual(json.loads((root / runner.RECEIPT).read_text())['state'], 'evaluation_failed')
            self.assertTrue((root / runner.OUTPUT / 'evaluation_attempt.lock').exists())

    def test_existing_attempt_lock_prevents_concurrent_target_access(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); candidate, protocol, metadata = self.evaluation_fixture(root)
            (root / runner.OUTPUT / 'evaluation_attempt.lock').write_text('fictional-prior-attempt')
            with patch.object(runner, 'now_seoul', return_value=FUTURE), patch.object(runner, 'verify_protocol', return_value=protocol), \
                 patch.object(runner, 'models', return_value=(candidate, metadata, None)), patch.object(runner, 'snapshot_hashes') as read:
                with self.assertRaises(FileExistsError): runner.evaluate_targets(root)
                read.assert_not_called()

    def test_synthetic_receipt_cannot_enter_real_evaluation(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); candidate, protocol, metadata = self.evaluation_fixture(root, synthetic=True)
            with patch.object(runner, 'now_seoul', return_value=FUTURE), patch.object(runner, 'verify_protocol', return_value=protocol), \
                 patch.object(runner, 'models', return_value=(candidate, metadata, None)), patch.object(runner, 'snapshot_hashes') as read:
                with self.assertRaises(ValueError): runner.evaluate_targets(root)
                read.assert_not_called()


if __name__ == '__main__': unittest.main()
