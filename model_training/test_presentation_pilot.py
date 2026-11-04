"""Synthetic pilot-only clocks/API; real November outcome prices never read."""
from datetime import datetime
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import presentation_pilot as pilot
from test_prospective_study import event, protocol
from test_trade_snapshot_store import xml_page


def row(day='5', **changes):
    return dict({'aptSeq': '43113-1', 'sggCd': '43113', 'excluUseAr': '50', 'floor': '5',
        'buildYear': '2000', 'dealYear': '2026', 'dealMonth': '11', 'dealDay': day,
        'dealAmount': '100', 'cdealType': '', 'cdealDay': ''}, **changes)


class PresentationPilotTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.plan = {'deadline': '2026-11-11', 'target_start_inclusive': '2026-11-05',
            'target_end_inclusive': '2026-11-08', 'observation_start_inclusive': '2026-11-10',
            'observation_end_inclusive': '2026-11-11'}
        self.p = protocol(); self.events = [event()]
        patch.object(pilot, 'context', return_value=(self.plan, self.p, self.events)).start()
        self.clock = patch.object(pilot.snapshots, 'now_seoul', return_value=datetime.fromisoformat('2026-11-10T10:00:00+09:00')).start()
        self.addCleanup(patch.stopall)
        (self.root / pilot.PLAN).parent.mkdir(parents=True)
        (self.root / pilot.PLAN).write_text('{}')
        (self.root / pilot.study.LOCAL).mkdir(parents=True)
        (self.root / pilot.study.LOCAL / 'seal.json').write_text('{}')

    def observe(self, rows):
        session = Mock(); session.get.return_value = Mock(status_code=200, content=xml_page(rows))
        with patch.object(pilot.requests, 'Session', return_value=session):
            return pilot.collect_and_score(self.root, lambda: 'synthetic-test-credential')

    def test_secondary_window_does_not_rewrite_original_30_day_plan(self):
        before = dict(self.p)
        a = pilot.score([row('8')], self.p, self.events, self.plan)
        b = pilot.score([row('9')], self.p, self.events, self.plan)
        self.assertEqual(a['matched_requests'], 1); self.assertEqual(b['matched_requests'], 0)
        self.assertEqual(self.p, before)
        self.assertTrue(a['provisional']); self.assertFalse(a['model_adoption_allowed'])
        self.assertFalse(a['report_completeness_proven'])

    def test_early_or_late_observation_never_requests_key_or_network(self):
        for day in ['2026-11-04', '2026-11-12']:
            self.clock.return_value = datetime.fromisoformat(day + 'T10:00:00+09:00')
            provider = Mock()
            with patch.object(pilot.requests, 'Session') as session, self.assertRaises(ValueError):
                pilot.collect_and_score(self.root, provider)
            provider.assert_not_called(); session.assert_not_called()
            self.assertFalse((self.root / pilot.LOCAL).exists())

    def test_actual_collector_scoring_on_synthetic_XML_is_provisional_and_once_only(self):
        result = self.observe([row()])
        self.assertEqual(result['matched_requests'], 1)
        self.assertFalse(result['final_evaluation_complete'])
        self.assertTrue((self.root / pilot.LOCAL / 'page0001.xml').exists())
        with self.assertRaises(ValueError): self.observe([row()])

    def test_empty_reporting_produces_no_accuracy_instead_of_fake_zero_error(self):
        result = self.observe([])
        self.assertEqual(result['matched_requests'], 0)
        self.assertIsNone(result['same_row_metrics'])
        self.assertFalse(result['meets_engineering_screen'])

    def test_repeated_and_cancelled_rows_are_not_successful_predictions(self):
        for rows, status in [([row(), row()], 'ambiguous'), ([row(cdealType='O')], 'cancelled')]:
            result = pilot.score(rows, self.p, self.events, self.plan)
            self.assertEqual(result['status_counts'], {status: 1})

    def test_source_future_date_or_secret_echo_never_creates_result(self):
        with self.assertRaises(RuntimeError): self.observe([row('20')])
        self.assertTrue((self.root / pilot.LOCAL / 'FAILED.json').exists())
        self.assertFalse((self.root / pilot.LOCAL / 'result.json').exists())


if __name__ == '__main__': unittest.main()
