"""Synthetic API XML -> complete snapshots -> selection -> REAL adapter scoring.

Only disposable fixture directories and clocks are used. No real future source,
model, production forecast or credential is touched by this test suite.
"""
from contextlib import redirect_stdout
from datetime import datetime
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import prospective_outcomes as flow
import prospective_study as study
import trade_snapshot_store as snapshots
from test_prospective_study import event, protocol
from test_trade_snapshot_store import xml_page


def raw(identifier, month='11', day='5', amount='100', **changes):
    row = {'aptSeq': identifier, 'sggCd': '43113', 'excluUseAr': '50.000', 'floor': '5',
        'buildYear': '2000', 'dealYear': '2026', 'dealMonth': month, 'dealDay': day,
        'dealAmount': amount, 'cdealType': '', 'cdealDay': ''}
    row.update(changes)
    return row


class OutcomeWorkflowTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.p = protocol(); self.p['forecast_date'] = '2026-11-04'
        self.events = [event('43113-' + str(i), price=110 if i != 5 else 180, blocked=i == 8)
                       for i in range(1, 9)]
        self.seal = {'registered_requests': 8, 'registered_ids': 8}
        self.now = datetime.fromisoformat('2027-01-30T10:00:00+09:00')
        self.patches = []
        for obj, name, kwargs in [
                (flow, 'context', {'return_value': (self.p, self.seal, self.events)}),
                (study, 'verify_forecasts', {'return_value': (self.p, self.seal, self.events)}),
                (snapshots, 'now_seoul', {'side_effect': lambda: self.now}),
                (study, 'now_seoul', {'side_effect': lambda: self.now})]:
            self.patches.append(patch.object(obj, name, **kwargs).start())
        self.addCleanup(patch.stopall)
        (self.root / flow.PLAN).parent.mkdir(parents=True)
        (self.root / flow.PLAN).write_text('{}')
        (self.root / study.LOCAL).mkdir(parents=True)
        self.forecast = self.root / study.LOCAL / 'seal.json'; self.forecast.write_text('{"fixture":true}')
        self.november = [raw('43113-1'), raw('43113-2', cdealType='O'),
            raw('43113-3'), raw('43113-3'), raw('43113-4'), raw('43113-4', amount='120'),
            raw('43113-6', day='4'), raw('43113-8')]
        self.december = [raw('43113-5', month='12', day='4', amount='200'),
                         raw('43113-7', month='12', day='5')]

    def collect(self):
        session = Mock()
        session.get.side_effect = [Mock(status_code=200, content=xml_page(rows))
                                   for rows in [self.november, self.december]]
        with patch.object(snapshots.requests, 'Session', return_value=session), redirect_stdout(io.StringIO()):
            result = flow.collect(self.root, credential_provider=lambda: 'synthetic-test-credential')
        self.assertEqual(session.get.call_count, 2)
        return result

    def prepared(self):
        self.collect()
        self.now = datetime.fromisoformat('2027-01-31T10:00:00+09:00')
        return flow.prepare(self.root)

    def test_complete_synthetic_source_to_existing_evaluate_without_any_model(self):
        before = self.forecast.read_bytes()
        binding = self.prepared()
        self.assertEqual(binding['accounting']['raw_rows'], 10)
        self.assertEqual(binding['accounting']['cancelled_rows'], 1)
        self.assertEqual(binding['accounting']['flagged_identical_clean_rows'], 2)
        with patch.object(study, 'load_candidate', side_effect=AssertionError('no model during score')), \
                patch.object(study, 'forecast_batch', side_effect=AssertionError('no reforecast')):
            result = flow.evaluate(self.root)
        self.assertEqual(result['status_counts'], {'matched': 2, 'cancelled': 1,
            'ambiguous': 2, 'unmatched': 2, 'blocked': 1})
        self.assertEqual(result['registered_requests'], 8)
        self.assertEqual(result['matched_fraction_of_registered'], .25)
        self.assertEqual(result['same_row_metrics']['candidate']['mae_manwon'], 15)
        self.assertEqual(result['same_row_metrics']['candidate']['mape_percent'], 10)
        self.assertTrue(all(result['same_row_metrics'][k]['rows'] == 2 for k in study.MODELS))
        self.assertFalse(result['meets_engineering_screen'])
        self.assertFalse(result['automatic_adoption'])
        self.assertEqual(before, self.forecast.read_bytes())

    def test_early_actions_never_prompt_create_attempt_or_request_http(self):
        self.now = datetime.fromisoformat('2026-11-04T10:00:00+09:00')
        provider = Mock()
        with patch.object(snapshots.requests, 'Session') as session:
            for action in [lambda: flow.collect(self.root, provider), lambda: flow.prepare(self.root),
                           lambda: flow.evaluate(self.root)]:
                with self.assertRaises(ValueError): action()
        provider.assert_not_called(); session.assert_not_called()
        self.assertFalse((self.root / flow.LOCAL).exists())

    def test_buffer_gate_checks_both_months_before_credentials(self):
        self.now = datetime.fromisoformat('2027-01-01T10:00:00+09:00')
        provider = Mock()
        with self.assertRaises(ValueError): flow.collect(self.root, provider)
        provider.assert_not_called()

    def test_readiness_is_metadata_only_and_explains_each_existing_rule(self):
        self.now = datetime.fromisoformat('2026-11-04T10:00:00+09:00')
        with patch.object(snapshots, 'verify_snapshot', side_effect=AssertionError('status must not open XML')):
            result = flow.readiness(self.root)
        self.assertEqual(result['collection_not_before_by_month'], {'202611': '2026-12-30', '202612': '2027-01-30'})
        self.assertFalse(result['collection_allowed_now'])
        self.assertFalse(result['status_opened_future_xml_or_prices'])
        self.assertIsNone(result['accuracy_metrics'])
        self.assertFalse(result['automatic_collection'])

    def test_same_day_selection_waits_without_creating_irreversible_preparation(self):
        self.collect()
        status = flow.readiness(self.root)
        self.assertEqual(status['not_yet_available_source_versions_by_month'], {'202611': 1, '202612': 1})
        with self.assertRaises(ValueError): flow.prepare(self.root)
        self.assertFalse((self.root / flow.LOCAL / 'preparation_attempt').exists())

    def test_source_binding_cannot_be_reselected_or_recollected_after_prepare(self):
        self.prepared()
        with self.assertRaises(FileExistsError): flow.prepare(self.root)
        with patch.object(snapshots.requests, 'Session') as session, self.assertRaises(ValueError): flow.collect(self.root)
        session.assert_not_called()

    def test_modified_prepared_source_never_produces_metrics_or_retry(self):
        binding = self.prepared()
        path = self.root / '.work/trade_snapshot_datasets' / binding['dataset_id'] / 'raw.csv'
        path.write_bytes(path.read_bytes() + b' ')
        with self.assertRaises(ValueError): flow.evaluate(self.root)
        self.assertTrue((self.root / study.LOCAL / 'outcome_attempt/first_access.json').exists())
        self.assertFalse((self.root / study.LOCAL / 'outcome_attempt/evaluation.json').exists())
        with self.assertRaises(FileExistsError): flow.evaluate(self.root)

    def test_repeat_evaluation_refused_and_first_access_preserved(self):
        self.prepared(); flow.evaluate(self.root)
        access = self.root / study.LOCAL / 'outcome_attempt/first_access.json'
        before = access.read_bytes()
        with self.assertRaises(FileExistsError): flow.evaluate(self.root)
        self.assertEqual(before, access.read_bytes())

    def test_reserved_months_and_different_study_cannot_be_supplied(self):
        p = dict(self.p, target_start_inclusive='2026-10-01')
        with self.assertRaises(ValueError): flow.target_months(p)

    def test_incomplete_cancelled_identity_stops_instead_of_dropping_source(self):
        self.november[1]['floor'] = ''
        self.prepared()
        with self.assertRaises(ArithmeticError): flow.evaluate(self.root)
        self.assertFalse((self.root / study.LOCAL / 'outcome_attempt/evaluation.json').exists())


if __name__ == '__main__':
    unittest.main()
