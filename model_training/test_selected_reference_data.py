"""Entire selection-to-reference flow using fictional HTTP, dates and trades."""
import copy
from datetime import datetime, timedelta
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import selected_reference_data as selected
import trade_snapshot_store as snapshots
from trade_snapshot_pipeline import prepare_dataset
from test_trade_snapshot_store import xml_page
from test_trade_snapshot_pipeline import trade
from versioned_model_data import InputUnavailable, sha256

COLLECTED = datetime.fromisoformat('2026-09-30T10:00:00+09:00')
SELECTED = datetime.fromisoformat('2026-10-01T10:00:00+09:00')


class SelectedReferenceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = self.root / '.work/trade_snapshots'
        self.clock = patch.object(snapshots, 'now_seoul', return_value=COLLECTED).start()
        self.addCleanup(patch.stopall)
        original = Path(__file__).resolve().parents[1]
        policy = json.loads((original / 'model_training/candidate_scope_policy_20261102.json').read_text())
        catalog_name = 'data/processed/apartment_catalog_reviewed_20261102.json'
        catalog = {'items': [{'apartment_id': '43113-fixture', 'dong_code': '4311310000', 'built_year': 2010,
            'selection_status': 'selectable', 'identity_review_status': 'not_individually_reviewed'},
            {'apartment_id': '43113-51', 'dong_code': '4311310000', 'built_year': 2010,
            'selection_status': 'selectable', 'identity_review_status': 'not_individually_reviewed'}]}
        self.write(catalog_name, catalog)
        policy['inputs_sha256'] = {catalog_name: sha256(self.root / catalog_name)}
        self.write('model_training/candidate_scope_policy_20261102.json', policy)
        self.write('reports/model_scope_policy_20261102/freeze_manifest.json', {
            'policy_sha256': sha256(self.root / 'model_training/candidate_scope_policy_20261102.json')})
        self.plan = {'contract_id': selected.CONTRACT, 'recorded_at': COLLECTED.isoformat(),
            'reserved_months': ['202610'], 'lookback_days': 365, 'minimum_age_days': 30,
            'minimum_own_rows': 3, 'scope_policy_id': policy['policy_id'],
            'existing_candidate_compatible': False, 'training_performed': False,
            'serving_enabled': False, 'real_target_access_enabled': False, 'old_bundles_mutated': False,
            'inputs_sha256': {}, 'protected_files_sha256': {}}
        self.write(selected.PLAN, self.plan)
        self.write(selected.LOCK, {'plan_sha256': sha256(self.root / selected.PLAN), 'recorded_before_selected_build': True})

    def write(self, name, value):
        path = self.root / name; path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(snapshots._json_bytes(value)); return path

    def raw(self, month='202608', **updates):
        return trade(str(int(month[-2:])), dealYear=month[:4], umdCd='10000', **updates)

    def sources(self, extra=None, select=True):
        self.clock.return_value = COLLECTED
        months = selected.window(SELECTED.date(), self.plan)[2]
        versions = []
        for month in months:
            rows = [self.raw(month)]
            if month == months[-1] and extra is not None: rows = extra
            session = Mock(); session.get.return_value = Mock(status_code=200, content=xml_page(rows))
            with patch.object(snapshots.requests, 'Session', return_value=session):
                versions.append(snapshots.collect_month(self.store, month, 'synthetic-test-credential')['snapshot_id'])
        self.clock.return_value = SELECTED
        if select:
            receipt = snapshots.select_versions(self.store, SELECTED.date().isoformat(), months)
            prepared = prepare_dataset(self.store, self.root / '.work/trade_snapshot_datasets', receipt_id=receipt['receipt_id'])
        else:
            prepared = prepare_dataset(self.store, self.root / '.work/trade_snapshot_datasets', versions=versions)
        dataset = prepared['dataset_id']
        digest = sha256(self.root / '.work/trade_snapshot_datasets' / dataset / 'manifest.json')
        return dataset, digest

    def bundle(self, extra=None):
        dataset, digest = self.sources(extra)
        result = selected.build_selected(dataset, digest, self.root)
        expected = {key: result[key] for key in ['contract_id', 'input_version', 'manifest_sha256']}
        return selected.SelectedReferenceBundle(dataset, expected, self.root), dataset, digest, expected

    def request(self):
        return dict(region_code='43113', apartment_id='43113-fixture', as_of_date='2026-10-01', area=84.5, floor=5, built_year=2010)

    def test_complete_selected_flow_and_reload_without_any_model_loading(self):
        with patch('joblib.load', side_effect=AssertionError('unexpected model load')) as load:
            bundle, dataset, _, expected = self.bundle()
            frame, checks = bundle.reference_for(self.request())
        self.assertEqual(len(frame), 11)
        self.assertEqual(checks['own_trade_rows'], 11)
        self.assertTrue(checks['input_checks_passed'])
        self.assertFalse(checks['existing_candidate_compatible']); self.assertFalse(checks['serving_enabled'])
        self.assertFalse(bundle.manifest['training_inputs_included'])
        self.assertEqual(bundle.manifest['selection']['as_of'], '2026-10-01')
        self.assertEqual(expected['input_version'], 'selected-reference-' + dataset)
        load.assert_not_called()

    def test_unselected_preparation_stops_before_source_row_verification(self):
        dataset, digest = self.sources(select=False)
        with patch.object(selected, 'verify_dataset') as verify:
            with self.assertRaises(ValueError): selected.build_selected(dataset, digest, self.root)
        verify.assert_not_called()
        self.assertFalse((self.root / selected.OUTPUT).exists())

    def test_wrong_external_source_hash_stops_before_verification(self):
        dataset, _ = self.sources()
        with patch.object(selected, 'verify_dataset') as verify:
            with self.assertRaises(ValueError): selected.build_selected(dataset, 'wrong', self.root)
        verify.assert_not_called()

    def test_missing_month_and_reserved_month_stop_before_any_target_page_access(self):
        dataset, digest = self.sources()
        path = self.root / '.work/trade_snapshot_datasets' / dataset / 'manifest.json'
        original = json.loads(path.read_text())
        for reserved in (False, True):
            changed = copy.deepcopy(original)
            if reserved:
                changed['selection']['as_of'] = '2026-11-03'
                self.clock.return_value = SELECTED.replace(month=11, day=3)
            else: changed['sources'].pop()
            path.write_bytes(snapshots._json_bytes(changed))
            with patch.object(selected, 'verify_dataset') as verify:
                with self.assertRaises(ValueError): selected.build_selected(dataset, sha256(path), self.root)
            verify.assert_not_called()

    def test_selected_source_is_never_reused_for_another_actual_day(self):
        dataset, digest = self.sources(); self.clock.return_value = SELECTED + timedelta(days=1)
        with self.assertRaises(ValueError): selected.build_selected(dataset, digest, self.root)

    def test_same_day_unavailable_and_reserved_months_make_no_selection_or_output(self):
        self.sources(); self.clock.return_value = SELECTED.replace(month=11, day=3)
        with patch.object(snapshots, 'select_versions') as select, patch.object(selected, 'prepare_dataset') as prepare:
            report = selected.preflight(self.root)
            with self.assertRaises(InputUnavailable): selected.select_prepare(self.root)
        self.assertIn('202610', report['reserved_months_blocking'])
        self.assertFalse(report['ready_to_select_and_build'])
        select.assert_not_called(); prepare.assert_not_called()
        self.assertFalse((self.root / selected.OUTPUT).exists())

    def test_preflight_does_not_open_pages_for_reserved_month(self):
        self.clock.return_value = SELECTED.replace(month=11, day=3)
        folder = self.store / 'versions' / ('a' * 32); folder.mkdir(parents=True)
        (folder / 'COMMITTED.json').write_text('{}')
        (folder / 'manifest.json').write_text(json.dumps({'month': '202610'}))
        with patch.object(snapshots, 'verify_snapshot', side_effect=AssertionError('reserved page access')) as verify:
            report = selected.preflight(self.root)
        verify.assert_not_called(); self.assertEqual(report['reserved_months_blocking'], ['202610'])

    def test_same_day_collections_are_not_yet_selectable(self):
        self.sources(); self.clock.return_value = COLLECTED
        report = selected.preflight(self.root)
        self.assertFalse(report['ready_to_select_and_build'])
        self.assertEqual(len(report['not_yet_available_months']), 11)
        self.assertEqual(report['selectable_months'], [])

    def test_required_months_cover_leap_year_and_exact_half_open_boundaries(self):
        start, end, months = selected.window(datetime.fromisoformat('2026-10-01').date(), self.plan)
        self.assertEqual((start, end), ('2025-10-01', '2026-09-01'))
        self.assertEqual((months[0], months[-1]), ('202510', '202608'))
        start, end, months = selected.window(datetime.fromisoformat('2024-03-01').date(), self.plan)
        self.assertEqual(start, '2023-03-02'); self.assertEqual(end, '2024-01-31')
        self.assertEqual(months[-1], '202401')

    def test_available_complete_months_can_select_and_prepare_new_dataset(self):
        self.sources(select=False)
        result = selected.select_prepare(self.root)
        self.assertFalse(result['model_fitted']); self.assertFalse(result['serving_enabled'])
        self.assertTrue((self.root / '.work/trade_snapshot_datasets' / result['dataset_id'] / 'COMMITTED.json').exists())
        self.assertFalse((self.root / selected.OUTPUT).exists())

    def test_all_duplicate_occurrences_and_conflict_rows_quarantined_without_collapse(self):
        rows = [self.raw(), self.raw(), self.raw(aptSeq='43113-51'), self.raw(floor='7', dealAmount='35000')]
        bundle, _, _, _ = self.bundle(rows)
        summary = bundle.manifest['summary']
        self.assertEqual(summary['quarantined_window_rows'], 3)
        self.assertEqual(summary['reason_counts']['identical_rows_require_review'], 2)
        self.assertEqual(summary['reason_counts']['known_identity_source_conflict'], 1)
        self.assertEqual(summary['reference_rows'], 11)
        self.assertEqual(summary['source_rows_deleted'], 0)
        self.assertEqual(summary['duplicate_groups_collapsed'], 0)

    def test_cancelled_rows_are_preserved_in_source_and_absent_from_reference(self):
        bundle, dataset, _, _ = self.bundle([self.raw(), self.raw(cdealType='O', floor='')])
        source = json.loads((self.root / '.work/trade_snapshot_datasets' / dataset / 'manifest.json').read_text())
        self.assertEqual(source['accounting']['cancelled_rows'], 1)
        self.assertEqual(bundle.manifest['summary']['reference_rows'], 11)

    def test_missing_public_road_code_preserved_without_coordinate_fill(self):
        bundle, _, _, _ = self.bundle([self.raw(roadNmSggCd='43113', roadNmCd='1')])
        summary = bundle.manifest['summary']
        self.assertEqual(summary['provided_public_road_rows'], 1)
        self.assertEqual(summary['missing_public_road_rows'], 10)

    def test_source_mutation_after_build_stops_reload(self):
        _, dataset, _, expected = self.bundle()
        path = self.root / '.work/trade_snapshot_datasets' / dataset / 'data/apt_trade_heungdeok_clean.csv'
        path.write_bytes(path.read_bytes() + b'\n')
        with self.assertRaises(ValueError): selected.SelectedReferenceBundle(dataset, expected, self.root)

    def test_bundle_mutation_missing_commit_extra_file_or_wrong_binding_stops_reload(self):
        _, dataset, _, expected = self.bundle()
        folder = self.root / selected.OUTPUT / dataset
        with self.assertRaises(ValueError): selected.SelectedReferenceBundle(dataset, dict(expected, manifest_sha256='wrong'), self.root)
        extra = folder / 'extra.json'; extra.write_text('{}')
        with self.assertRaises(ValueError): selected.SelectedReferenceBundle(dataset, expected, self.root)
        extra.unlink()
        reference = folder / 'reference.csv'; reference.write_bytes(reference.read_bytes() + b'\n')
        with self.assertRaises(ValueError): selected.SelectedReferenceBundle(dataset, expected, self.root)
        (folder / 'COMMITTED.json').unlink()
        with self.assertRaises(OSError): selected.SelectedReferenceBundle(dataset, expected, self.root)

    def test_no_overwrite_of_existing_selected_bundle(self):
        _, dataset, digest, _ = self.bundle()
        with self.assertRaises(FileExistsError): selected.build_selected(dataset, digest, self.root)

    def test_plan_lock_or_dependency_changes_stop_before_reading_sources(self):
        self.clock.return_value = SELECTED
        (self.root / selected.LOCK).write_text('{}')
        with patch.object(snapshots, 'verify_snapshot') as verify:
            with self.assertRaises(ValueError): selected.preflight(self.root)
        verify.assert_not_called()

    def test_changed_pinned_dependency_stops_before_source_selection(self):
        path = self.root / 'reviewed_dependency.txt'; path.write_text('original public fixture')
        self.plan['inputs_sha256'] = {'reviewed_dependency.txt': sha256(path)}
        self.write(selected.PLAN, self.plan)
        self.write(selected.LOCK, {'plan_sha256': sha256(self.root / selected.PLAN), 'recorded_before_selected_build': True})
        path.write_text('changed public fixture')
        with patch.object(snapshots, 'select_versions') as select:
            with self.assertRaises(ValueError): selected.select_prepare(self.root)
        select.assert_not_called()

    def test_new_contract_is_rejected_by_existing_model_data_binding(self):
        from versioned_model_data import check_binding
        bundle, _, _, expected = self.bundle()
        with self.assertRaises(ValueError): check_binding(bundle.manifest, expected['manifest_sha256'], expected)

    def test_symlinked_selected_output_and_source_manifest_rejected(self):
        _, dataset, _, expected = self.bundle()
        folder = self.root / selected.OUTPUT / dataset
        real = folder / 'reference.csv'; renamed = folder / 'renamed.csv'; real.rename(renamed); real.symlink_to(renamed)
        with self.assertRaises(ValueError): selected.SelectedReferenceBundle(dataset, expected, self.root)

    def test_wrong_request_day_returns_unknown_history_not_zero(self):
        bundle, _, _, _ = self.bundle()
        for day in ('2026-09-30', '2026-10-02'):
            with self.assertRaises(InputUnavailable) as stopped: bundle.reference_for(dict(self.request(), as_of_date=day))
            self.assertIsNone(stopped.exception.checks['own_trade_rows'])

    def test_actual_day_changed_after_bundle_build_blocks_reuse(self):
        bundle, _, _, _ = self.bundle()
        self.clock.return_value = SELECTED + timedelta(days=1)
        with self.assertRaises(InputUnavailable) as stopped: bundle.reference_for(self.request())
        self.assertIn('not_actual_current_day', stopped.exception.checks['blocking_reasons'])
        self.assertIsNone(stopped.exception.checks['own_trade_rows'])

    def test_fewer_than_three_own_rows_is_known_insufficient_support(self):
        bundle, _, _, _ = self.bundle()
        bundle.rows = bundle.rows[:2]
        with self.assertRaises(InputUnavailable) as stopped: bundle.reference_for(self.request())
        self.assertEqual(stopped.exception.checks['own_trade_rows'], 2)
        self.assertIn('insufficient_own_history', stopped.exception.checks['blocking_reasons'])

    def test_unknown_conflict_year_bounds_and_target_fields_cannot_enter_reference_requests(self):
        bundle, _, _, _ = self.bundle()
        for changed in ({'apartment_id': 'unknown'}, {'apartment_id': '43113-51'}, {'built_year': 2011}, {'area': 1000}):
            with self.assertRaises(InputUnavailable): bundle.reference_for(dict(self.request(), **changed))
        with self.assertRaises(ValueError): bundle.reference_for(dict(self.request(), actual_manwon=1))

    def test_partial_window_boundaries_are_half_open_and_stay_accounted(self):
        policy, items = selected.rules(self.root)
        rows = []
        for i, day in enumerate(('1', '2', '30')):
            row = self.raw(dealDay=day)
            row.update(source_csv_row=str(i+2), snapshot_id='a'*32, source_month='202608',
                contract_date='2026-08-' + day.zfill(2), area='84.50', built_year='2010', price_manwon='30000', identical_raw_row_flag='0')
            rows.append(row)
        refs, decisions, summary = selected.reviewed_rows(rows, policy, items, '2026-08-02', '2026-08-30')
        self.assertEqual(len(refs), 1); self.assertEqual(summary['outside_window_rows'], 2)
        self.assertEqual(len(decisions), 3)

    def test_existing_plan_cannot_be_recorded_again(self):
        with self.assertRaises(ValueError): selected.record_plan(self.root)


if __name__ == '__main__': unittest.main()
