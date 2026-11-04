"""Synthetic sources exercise batch completeness and preparation/selection boundaries."""
from contextlib import redirect_stdout, redirect_stderr
from datetime import datetime
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import manage_trade_snapshot_pipeline as cli
import trade_snapshot_pipeline as pipeline
import trade_snapshot_store as snapshots
from test_trade_snapshot_store import xml_page

NOW = datetime.fromisoformat('2026-11-03T10:00:00+09:00')


def trade(month='6', **changes):
    return {**dict(dealYear='2026', dealMonth=month, dealDay='1', sggCd='43113',
                   aptSeq='43113-fixture', dealAmount='30,000', excluUseAr='84.50',
                   floor='5', buildYear='2010', cdealType='', cdealDay=''), **changes}


class PipelineTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.store = self.root / 'store'
        self.datasets = self.root / 'datasets'
        self.clock = patch.object(snapshots, 'now_seoul', return_value=NOW).start()
        self.addCleanup(patch.stopall)

    def snapshot(self, month='202606', rows=None, pages=None):
        if rows is None:
            rows = [trade(str(int(month[-2:])))]
        session = Mock()
        session.get.side_effect = [Mock(status_code=200, content=content)
                                   for content in (pages or [xml_page(rows)])]
        with patch.object(snapshots.requests, 'Session', return_value=session):
            return snapshots.collect_month(self.store, month, 'synthetic-test-credential')['snapshot_id']

    def prepared(self, versions):
        return pipeline.prepare_dataset(self.store, self.datasets, versions=versions)

    def test_full_range_preflight_rejects_october_before_key_lookup(self):
        with patch('sys.argv', ['pipeline', 'collect-range', '--start', '202609', '--end', '202610']), \
                patch.object(cli.getpass, 'getpass') as prompt, \
                patch.object(pipeline, 'collect_batch') as collect, \
                redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stopped:
            cli.main()
        self.assertEqual(stopped.exception.code, 1)
        prompt.assert_not_called(); collect.assert_not_called()

    def test_month_range_includes_year_boundary_and_rejects_invalid_ranges(self):
        self.assertEqual(pipeline.month_range('202512', '202602'), ['202512', '202601', '202602'])
        for start, end in [('202606', '202605'), ('202613', '202613'), ('202001', '202609')]:
            with self.subTest(start=start), self.assertRaises(ValueError):
                pipeline.month_range(start, end)

    def test_same_day_complete_month_is_reused_without_new_http(self):
        version = self.snapshot()
        plan = pipeline.plan_batch(self.store, '202606', '202606')
        self.assertEqual(plan['reused'], {'202606': version})
        with patch.object(snapshots, 'collect_month') as collect, redirect_stdout(io.StringIO()):
            batch = pipeline.collect_batch(self.store, '202606', '202606')
        collect.assert_not_called()
        self.assertEqual(batch['new_months_collected'], 0)
        self.assertEqual(pipeline.load_batch(self.store, batch['batch_id']), batch)

    def test_previous_day_version_is_not_reused_as_new_observation(self):
        self.snapshot()
        self.clock.return_value = datetime.fromisoformat('2026-11-04T10:00:00+09:00')
        plan = pipeline.plan_batch(self.store, '202606', '202606')
        self.assertEqual(plan['to_collect'], ['202606'])

    def test_batch_failure_preserves_completed_sources_without_commit(self):
        self.snapshot('202605')
        with patch.object(snapshots, 'collect_month', side_effect=RuntimeError('failure')), \
                redirect_stdout(io.StringIO()), self.assertRaises(RuntimeError):
            pipeline.collect_batch(self.store, '202605', '202606', 'synthetic-test-credential')
        self.assertFalse(list((self.store / 'batch_runs').rglob('COMMITTED.json')))
        self.assertTrue(list((self.store / 'batch_runs').rglob('FAILED.json')))
        self.assertEqual(len(list((self.store / 'versions').glob('*/COMMITTED.json'))), 1)

    def test_two_month_dataset_prepares_without_waiting_for_asof_availability(self):
        june = self.snapshot()
        may = self.snapshot('202605')
        result = self.prepared([june, may])
        self.assertEqual([item['month'] for item in result['sources']], ['202605', '202606'])
        self.assertEqual(result['accounting']['clean_rows'], 2)
        self.assertEqual(result['usage'], 'preparation_only_unselected')
        self.assertFalse(result['model_fitted'])
        pipeline.verify_dataset(self.store, self.datasets, result['dataset_id'])

    def test_unselected_preparation_cannot_be_presented_as_asof_selected(self):
        result = self.prepared([self.snapshot()])
        with self.assertRaises(ValueError):
            pipeline.verify_dataset(self.store, self.datasets, result['dataset_id'], require_selection=True)

    def test_eligible_selection_to_preprocessing_and_reload_preserves_receipt(self):
        version = self.snapshot()
        self.clock.return_value = datetime.fromisoformat('2026-11-04T10:00:00+09:00')
        receipt = snapshots.select_versions(self.store, '2026-11-04', ['202606'])
        prepared = pipeline.prepare_dataset(self.store, self.datasets, receipt_id=receipt['receipt_id'])
        checked = pipeline.verify_dataset(self.store, self.datasets, prepared['dataset_id'], require_selection=True)
        self.assertEqual(checked['selection']['receipt_id'], receipt['receipt_id'])
        self.assertEqual(checked['sources'][0]['snapshot_id'], version)

    def test_same_day_select_prepare_stops_without_any_dataset(self):
        self.snapshot()
        with self.assertRaises(ValueError):
            receipt = snapshots.select_versions(self.store, '2026-11-03', ['202606'])
            pipeline.prepare_dataset(self.store, self.datasets, receipt_id=receipt['receipt_id'])
        self.assertFalse(self.datasets.exists())

    def test_exact_duplicates_retained_and_cancellations_separated(self):
        version = self.snapshot(rows=[trade(), trade(), trade(cdealType='O', floor='')])
        result = self.prepared([version])
        self.assertEqual(result['accounting']['raw_rows'], 3)
        self.assertEqual(result['accounting']['cancelled_rows'], 1)
        self.assertEqual(result['accounting']['clean_rows'], 2)
        self.assertEqual(result['accounting']['flagged_identical_clean_rows'], 2)
        pipeline.verify_dataset(self.store, self.datasets, result['dataset_id'])

    def test_duplicate_across_pages_is_still_flagged(self):
        rows = [trade(dealAmount=str(10000 + index)) for index in range(1000)] + [trade(dealAmount='10000')]
        version = self.snapshot(pages=[xml_page(rows[:1000], 1001), xml_page(rows[1000:], 1001, 2)])
        result = self.prepared([version])
        self.assertEqual(result['accounting']['flagged_identical_clean_rows'], 2)

    def test_duplicate_month_versions_are_not_merged(self):
        first = self.snapshot()
        self.clock.return_value = datetime.fromisoformat('2026-11-03T11:00:00+09:00')
        second = self.snapshot(rows=[trade(dealAmount='32000')])
        with self.assertRaises(ValueError):
            self.prepared([first, second])

    def test_tampered_source_is_rejected_before_dataset_creation(self):
        version = self.snapshot()
        page = self.store / 'versions' / version / 'page0001.xml'
        page.write_bytes(page.read_bytes() + b' ')
        with self.assertRaises(ValueError):
            self.prepared([version])
        self.assertFalse(self.datasets.exists())

    def test_prepared_file_mutation_and_surplus_file_are_rejected(self):
        result = self.prepared([self.snapshot()])
        folder = self.datasets / result['dataset_id']
        extra = folder / 'extra.json'; extra.write_text('{}')
        with self.assertRaises(ValueError):
            pipeline.verify_dataset(self.store, self.datasets, result['dataset_id'])
        extra.unlink()
        clean = folder / 'data/apt_trade_heungdeok_clean.csv'
        clean.write_bytes(clean.read_bytes().replace(b'30000', b'90000'))
        with self.assertRaises(ValueError):
            pipeline.verify_dataset(self.store, self.datasets, result['dataset_id'])

    def test_invalid_numeric_input_leaves_failed_attempt_and_no_commit(self):
        version = self.snapshot(rows=[trade(excluUseAr='bad')])
        with self.assertRaises(RuntimeError):
            self.prepared([version])
        self.assertFalse(list(self.datasets.rglob('COMMITTED.json')))
        self.assertTrue(list(self.datasets.rglob('FAILED.json')))

    def test_empty_overall_source_is_rejected_but_empty_month_can_join_valid_month(self):
        empty = self.snapshot(rows=[])
        with self.assertRaises(ValueError):
            self.prepared([empty])
        nonempty = self.snapshot('202605')
        result = self.prepared([nonempty, empty])
        self.assertEqual(result['accounting']['clean_rows'], 1)
        self.assertEqual(len(result['sources']), 2)

    def test_selection_binding_change_is_rejected(self):
        self.snapshot()
        self.clock.return_value = datetime.fromisoformat('2026-11-04T10:00:00+09:00')
        receipt = snapshots.select_versions(self.store, '2026-11-04', ['202606'])
        result = pipeline.prepare_dataset(self.store, self.datasets, receipt_id=receipt['receipt_id'])
        path = self.store / 'selection_receipts' / (receipt['receipt_id'] + '.json')
        changed = json.loads(path.read_text()); changed['requested_as_of_date'] = '2026-11-03'
        path.write_text(json.dumps(changed))
        with self.assertRaises(ValueError):
            pipeline.verify_dataset(self.store, self.datasets, result['dataset_id'], require_selection=True)


if __name__ == '__main__':
    unittest.main()
