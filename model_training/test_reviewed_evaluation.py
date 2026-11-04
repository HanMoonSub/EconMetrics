"""Fictional requests and labels only; no HTTP, real targets or training."""
import copy
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
from zoneinfo import ZoneInfo

from reviewed_evaluation_core import score_saved, validate_request
import run_reviewed_evaluation as runner
from trade_snapshot_store import _json_bytes
from versioned_model_data import InputUnavailable, sha256

NOW = datetime(2026, 11, 5, 10, tzinfo=ZoneInfo('Asia/Seoul'))


def protocol():
    return {'protocol_id': runner.PROTOCOL_ID, 'recorded_at': '2026-11-03T22:00:00+09:00',
        'artifact_version': runner.VERSION,
        'forecast_start_inclusive': '2026-11-04', 'forecast_end_exclusive': '2026-12-01',
        'horizon_days': 30, 'outcomes_not_before': '2027-01-30',
        'candidate_bundle_sha256': 'synthetic', 'consumer_binding': {'input_version': 'synthetic'},
        'region_code': '43113', 'available_from_date': '2026-11-04', 'selection_at_plan_time': None,
        'screen': {'minimum_matched_requests': 100, 'minimum_distinct_ids': 20,
                   'minimum_within_10_percent_rate': .8, 'minimum_relative_mae_reduction': .05}}


def request(index=0):
    return {'region_code': '43113', 'apartment_id': f'43113-fixture-{index % 20}',
            'as_of_date': '2026-11-05', 'area': 84., 'floor': index + 1, 'built_year': 2000}


def checks(blocked=False):
    return {'input_checks_passed': not blocked, 'blocking_reasons': ['dataset_selection_pending'] if blocked else [],
            'own_trade_rows': None if blocked else 4, 'warnings': ['quarantined_source_rows_excluded']}


def fixtures(count=2):
    events, outcomes = [], []
    for i in range(count):
        req = request(i)
        events.append({'event_id': str(i), 'request': req, 'recorded_at': NOW.isoformat(),
            'input_checks': checks(), 'candidate_manwon': 9500., 'baseline_manwon': 10000.})
        outcomes.append({'event_id': str(i), 'status': 'matched', 'match': {
            'request_features': {k: v for k, v in req.items() if k != 'as_of_date'},
            'contract_date': '2026-11-06', 'actual_manwon': 9000. if i % 2 == 0 else 11000.,
            'source_locator': f'synthetic-source-position-{i}', 'identical_raw_row_flag': False}})
    return events, {'first_access_at': '2027-01-30T10:00:00+09:00', 'rows': outcomes, 'synthetic_fixture_only': True}, {
        'protocol_id': runner.PROTOCOL_ID, 'sealed_at': '2026-12-01T09:00:00+09:00', 'event_count': count}


class SavedForecastScoringTests(unittest.TestCase):
    def test_arithmetic_matches_hand_calculation_and_same_rows(self):
        events, outcomes, seal = fixtures()
        result = score_saved(events, outcomes, seal, protocol())
        candidate = result['paired_same_row_results']['candidate']
        self.assertEqual(candidate['mae_manwon'], 1000.)
        self.assertAlmostEqual(candidate['rmse_manwon'], (1250000.) ** .5)
        self.assertEqual(candidate['within_10_percent_count'], 1)
        self.assertEqual(result['paired_same_row_results']['baseline']['mae_manwon'], 1000.)
        self.assertEqual(result['matched_requests'], 2)

    def test_blocked_unknown_history_stays_unknown_and_in_denominator(self):
        events, outcomes, seal = fixtures()
        events[0].update(input_checks=checks(True), candidate_manwon=None, baseline_manwon=None)
        outcomes['rows'][0].update(status='unmatched', match=None)
        result = score_saved(events, outcomes, seal, protocol())
        self.assertIsNone(events[0]['input_checks']['own_trade_rows'])
        self.assertEqual(result['coverage_of_registered_requests'], .5)
        self.assertEqual(result['exclusion_reason_counts']['dataset_selection_pending'], 1)
        self.assertEqual(result['excluded_requests'], 1)

    def test_empty_cohort_and_all_unmatched_have_no_score(self):
        for n in (0, 2):
            events, outcomes, seal = fixtures(n)
            for row in outcomes['rows']: row.update(status='unmatched', match=None)
            result = score_saved(events, outcomes, seal, protocol())
            self.assertIsNone(result['paired_same_row_results'])
            self.assertFalse(result['meets_fixture_screen'])

    def test_cancelled_ambiguous_and_missing_keep_full_coverage_denominator(self):
        events, outcomes, seal = fixtures(4)
        for row, status in zip(outcomes['rows'], ['cancelled', 'ambiguous', 'unmatched']):
            row.update(status=status, match=None)
        result = score_saved(events, outcomes, seal, protocol())
        self.assertEqual(result['matched_requests'], 1)
        self.assertEqual(result['coverage_of_registered_requests'], .25)
        self.assertEqual(sum(result['excluded_id_counts'].values()), 3)

    def test_missing_extra_or_duplicate_outcome_is_not_silently_dropped(self):
        for kind in ('missing', 'extra', 'duplicate'):
            events, outcomes, seal = fixtures()
            if kind == 'missing': outcomes['rows'].pop()
            elif kind == 'extra': outcomes['rows'].append(dict(outcomes['rows'][0], event_id='extra'))
            else: outcomes['rows'].append(copy.deepcopy(outcomes['rows'][0]))
            with self.subTest(kind=kind), self.assertRaises(ValueError): score_saved(events, outcomes, seal, protocol())

    def test_duplicate_event_id_rejected(self):
        events, outcomes, seal = fixtures()
        events[1]['event_id'] = events[0]['event_id']
        with self.assertRaises(ValueError): score_saved(events, outcomes, seal, protocol())

    def test_unsealed_or_early_access_and_backdated_predictions_rejected(self):
        for change in ('early_access', 'before_maturity', 'backdated', 'after_seal', 'before_plan'):
            events, outcomes, seal = fixtures()
            if change == 'early_access': outcomes['first_access_at'] = '2026-11-30T10:00:00+09:00'
            elif change == 'before_maturity': outcomes['first_access_at'] = '2027-01-29T10:00:00+09:00'
            elif change == 'backdated': events[0]['recorded_at'] = '2026-11-06T10:00:00+09:00'
            elif change == 'after_seal': seal['sealed_at'] = '2026-11-05T09:00:00+09:00'
            else: events[0]['recorded_at'] = '2026-11-02T10:00:00+09:00'
            with self.subTest(change=change), self.assertRaises(ValueError): score_saved(events, outcomes, seal, protocol())

    def test_no_naive_or_wrong_timezone_timestamps(self):
        for value in ('2027-01-30T10:00:00', '2027-01-30T10:00:00+00:00'):
            events, outcomes, seal = fixtures(); outcomes['first_access_at'] = value
            with self.assertRaises(ValueError): score_saved(events, outcomes, seal, protocol())

    def test_mismatched_features_horizon_or_identical_rows_rejected(self):
        for field, value in [('request_features', {}), ('contract_date', '2026-11-05'),
                             ('contract_date', '2026-12-06'), ('identical_raw_row_flag', True)]:
            events, outcomes, seal = fixtures(); outcomes['rows'][0]['match'][field] = value
            with self.subTest(field=field, value=value), self.assertRaises(ValueError): score_saved(events, outcomes, seal, protocol())

    def test_repeated_source_position_cannot_supply_two_targets(self):
        events, outcomes, seal = fixtures()
        outcomes['rows'][1]['match']['source_locator'] = outcomes['rows'][0]['match']['source_locator']
        with self.assertRaises(ValueError): score_saved(events, outcomes, seal, protocol())

    def test_nonfinite_or_nonpositive_prices_rejected_for_both_models_and_actuals(self):
        for key in ('candidate_manwon', 'baseline_manwon', 'actual_manwon'):
            for value in (0, -1, float('nan'), float('inf'), True):
                events, outcomes, seal = fixtures()
                (outcomes['rows'][0]['match'] if key == 'actual_manwon' else events[0])[key] = value
                with self.subTest(key=key, value=value), self.assertRaises(ValueError): score_saved(events, outcomes, seal, protocol())

    def test_blocked_rows_cannot_carry_prices_or_labels(self):
        events, outcomes, seal = fixtures(); events[0]['input_checks'] = checks(True)
        with self.assertRaises(ValueError): score_saved(events, outcomes, seal, protocol())

    def test_changing_labels_never_recomputes_or_mutates_predictions(self):
        events, outcomes, seal = fixtures(); before = copy.deepcopy(events)
        score_saved(events, outcomes, seal, protocol())
        outcomes['rows'][0]['match']['actual_manwon'] = 15000.
        score_saved(events, outcomes, seal, protocol())
        self.assertEqual(events, before)

    def test_synthetic_passing_screen_cannot_adopt_or_serve(self):
        events, outcomes, seal = fixtures(100)
        for row in outcomes['rows']: row['match']['actual_manwon'] = 9500.
        result = score_saved(events, outcomes, seal, protocol())
        self.assertTrue(result['meets_fixture_screen'])
        for key in ('qualifies_for_model_adoption', 'serving_enabled', 'final_evaluation_complete'):
            self.assertFalse(result[key])

    def test_real_outcomes_refused_by_pure_scorer(self):
        events, outcomes, seal = fixtures(); outcomes['synthetic_fixture_only'] = False
        with self.assertRaises(ValueError): score_saved(events, outcomes, seal, protocol())

    def test_targets_and_extra_fields_cannot_enter_requests(self):
        for key in ('actual_manwon', 'price_manwon', 'own_trade_rows', 'latitude'):
            with self.subTest(key=key), self.assertRaises(ValueError): validate_request(dict(request(), **{key: 1}))


class ForecastLedgerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        path = self.root / runner.PROTOCOL; path.parent.mkdir(parents=True); path.write_text('{}')
        self.p = protocol()
        path.write_bytes(_json_bytes(self.p))
        self.candidate = Mock()
        self.candidate.predict_research.return_value = {'artifact_version': runner.VERSION,
            'candidate_price_available': False, 'serving_approved': False,
            'input_checks': checks(), 'research_prediction_manwon': 9500.}
        self.baseline = Mock(); self.baseline.predict.return_value = [10000.]
        for name, kwargs in [('verify_protocol', {'return_value': self.p}),
                             ('now_seoul', {'return_value': NOW}),
                             ('models', {'return_value': (self.candidate, self.baseline)})]:
            patcher = patch.object(runner, name, **kwargs); patcher.start(); self.addCleanup(patcher.stop)

    def record(self, req=None): return runner.record_forecast(request() if req is None else req, self.root)

    def test_both_models_receive_price_free_identical_request_features(self):
        self.assertTrue(self.record()['forecast_available'])
        self.candidate.predict_research.assert_called_once_with(request())
        frame = self.baseline.predict.call_args.args[0]
        self.assertEqual(frame.to_dict('records'), [{k: request()[k] for k in runner.BASE}])
        entries = list((self.root / runner.LOCAL / 'events').iterdir())
        self.assertEqual(len(entries), 1)
        saved = json.loads((entries[0] / 'event.json').read_text())
        self.assertEqual(saved['recorded_at'], NOW.isoformat())
        self.assertFalse(saved['target_prices_accessed'])

    def test_blocked_request_saved_with_no_baseline_call_and_unknown_history(self):
        self.candidate.predict_research.side_effect = InputUnavailable(checks(True))
        result = self.record()
        self.assertFalse(result['forecast_available']); self.baseline.predict.assert_not_called()
        path = next((self.root / runner.LOCAL / 'events').glob('*/event.json'))
        event = json.loads(path.read_text())
        self.assertIsNone(event['candidate_manwon']); self.assertIsNone(event['baseline_manwon'])
        self.assertIsNone(event['input_checks']['own_trade_rows'])

    def test_backdating_and_future_dates_stop_before_models(self):
        for day in ('2026-11-04', '2026-11-06'):
            with self.assertRaises(ValueError): self.record(dict(request(), as_of_date=day))
        runner.models.assert_not_called()

    def test_forecast_before_plan_or_after_window_stops(self):
        self.p['recorded_at'] = (NOW + timedelta(seconds=1)).isoformat()
        with self.assertRaises(ValueError): self.record()
        runner.models.assert_not_called()

    def test_target_in_request_stops_before_models(self):
        with self.assertRaises(ValueError): self.record(dict(request(), actual_manwon=9500))
        runner.models.assert_not_called()

    def test_duplicate_request_cannot_replace_saved_forecast(self):
        self.record()
        with self.assertRaises(FileExistsError): self.record()
        self.candidate.predict_research.assert_called_once()

    def test_failed_attempt_remains_and_prevents_seal(self):
        self.candidate.predict_research.side_effect = RuntimeError('synthetic failure')
        with self.assertRaises(RuntimeError): self.record()
        runner.now_seoul.return_value = NOW.replace(month=12, day=1)
        with self.assertRaises(ValueError): runner.seal_cohort(self.root)

    def test_no_early_seal(self):
        self.record()
        with self.assertRaises(ValueError): runner.seal_cohort(self.root)

    def test_seal_prevents_append_reseal_and_detects_tampering(self):
        self.record()
        runner.now_seoul.return_value = NOW.replace(month=12, day=1)
        runner.seal_cohort(self.root); runner.verify_seal(self.root)
        with self.assertRaises(FileExistsError): runner.seal_cohort(self.root)
        runner.now_seoul.return_value = NOW
        with self.assertRaises(ValueError): self.record(request(1))
        path = next((self.root / runner.LOCAL / 'events').glob('*/event.json'))
        data = json.loads(path.read_text()); data['candidate_manwon'] += 1
        path.write_bytes(_json_bytes(data))
        with self.assertRaises(ValueError): runner.verify_seal(self.root)

    def test_sealed_ledger_connects_to_synthetic_scorer_without_model_calls(self):
        self.record()
        runner.now_seoul.return_value = NOW.replace(month=12, day=1)
        runner.seal_cohort(self.root)
        seal = runner.verify_seal(self.root)
        events = [json.loads(path.read_text()) for path in (self.root / runner.LOCAL / 'events').glob('*/event.json')]
        _, outcomes, _ = fixtures(1)
        outcomes['rows'][0]['event_id'] = events[0]['event_id']
        self.candidate.predict_research.reset_mock(); self.baseline.predict.reset_mock()
        result = score_saved(events, outcomes, seal, self.p)
        self.assertEqual(result['matched_requests'], 1)
        self.candidate.predict_research.assert_not_called(); self.baseline.predict.assert_not_called()

    def test_late_or_removed_event_invalidates_seal(self):
        self.record()
        runner.now_seoul.return_value = NOW.replace(month=12, day=1)
        runner.seal_cohort(self.root)
        path = next((self.root / runner.LOCAL / 'events').glob('*/event.json'))
        path.unlink()
        with self.assertRaises(ValueError): runner.verify_seal(self.root)

    def test_midnight_or_clock_reversal_preserves_incomplete_attempt(self):
        runner.now_seoul.side_effect = [NOW, NOW + timedelta(days=1)]
        with self.assertRaises(ValueError): self.record()
        self.assertEqual(len(list((self.root / runner.LOCAL / 'events').glob('*/attempt.json'))), 1)
        self.assertFalse(list((self.root / runner.LOCAL / 'events').glob('*/event.json')))

    def test_real_evaluate_never_calls_models_or_opens_target(self):
        with self.assertRaises(ValueError), patch.object(Path, 'read_text', side_effect=AssertionError('target read')):
            runner.evaluate(self.root)
        runner.models.assert_not_called()

    def test_preflight_reports_blocks_without_forecast_calls(self):
        self.candidate.data = SimpleNamespace(review=SimpleNamespace(items={'43113-fixture': {'built_year': 2000}},
            check=lambda req: checks(True)))
        report = runner.preflight(self.root)
        self.assertEqual(report['unknown_history_count'], 1)
        self.assertFalse(report['current_version_can_be_unblocked_by_waiting'])
        self.candidate.predict_research.assert_not_called(); self.baseline.predict.assert_not_called()


class ProtocolBindingTests(unittest.TestCase):
    def test_changed_lock_stops_before_model_or_data_loading(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name, data in [(runner.PROTOCOL, protocol()), (runner.LOCK, {'protocol_sha256': 'wrong'})]:
                path = root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(_json_bytes(data))
            with patch.object(runner, 'verify_model_plan') as verify, patch.object(runner, 'models') as models:
                with self.assertRaises(ValueError): runner.preflight(root)
            verify.assert_not_called(); models.assert_not_called()

    def test_existing_plan_cannot_be_overwritten(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); path = root / runner.PROTOCOL; path.parent.mkdir(parents=True); path.write_text('{}')
            with patch.object(runner, 'verify_model_plan') as verify:
                with self.assertRaises(ValueError): runner.record_plan(root)
            verify.assert_not_called()


if __name__ == '__main__': unittest.main()
