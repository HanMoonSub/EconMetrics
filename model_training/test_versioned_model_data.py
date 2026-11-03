"""Synthetic boundaries and fail-closed consumer checks; no real target access."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from versioned_model_data import (CONTRACT, InputUnavailable, ModelDataBundle,
    check_binding, csv_bytes, partition, safe_path, sha256, window_rows)


def policy():
    return {'region_code': '43113', 'scope': {'known_conflict_ids': ['43113-51'],
        'feature_bounds': {'area': {'min': 10, 'max': 240}, 'floor': {'min': 1, 'max': 49},
                           'built_year': {'min': 1981, 'max': 2025}}},
        'reference': {'start_inclusive': '2024-01-01', 'training_end_exclusive': '2026-09-01',
                      'pool_end_exclusive': '2026-10-01'}}


def row(line='2', day='2026-08-31', **changes):
    value = dict(source_csv_row=line, contract_date=day, source_month=day.replace('-', '')[:6],
                 snapshot_id='a' * 32, aptSeq='43113-1', sggCd='43113', umdCd='10000',
                 area='84.5', floor='10', built_year='2015', price_manwon='40000',
                 identical_raw_row_flag='0', roadNmSggCd='43113', roadNmCd='123',
                 cdealType='', cdealDay='')
    value.update(changes)
    return value


def items():
    item = dict(selection_status='selectable', dong_code='4311310000', built_year=2015)
    return {'43113-1': item, '43113-51': item}


class PartitionTests(unittest.TestCase):
    def test_september_reference_does_not_enter_fit_or_feature_history(self):
        training, reference, summary = partition([row(), row('3', '2026-09-01')], policy(), items())
        self.assertEqual(len(training), 1)
        self.assertEqual(len(reference), 2)
        bundle = object.__new__(ModelDataBundle)
        bundle._training = training
        fit, history = bundle.offline_training_inputs()
        self.assertTrue(fit['contract_date'].lt('2026-09-01').all())
        fit.loc[0, 'area'] = 1
        self.assertEqual(history.loc[0, 'area'], 84.5)
        self.assertEqual(summary['reference_only_rows'], 1)

    def test_all_identical_occurrences_and_conflict_are_quarantined(self):
        rows = [row(), row('3', identical_raw_row_flag='1'), row('4', identical_raw_row_flag='1'),
                row('5', aptSeq='43113-51')]
        training, reference, summary = partition(rows, policy(), items())
        self.assertEqual([r['source_csv_row'] for r in reference], ['2'])
        self.assertEqual(summary['quarantined_rows'], 3)
        self.assertEqual(len(training), 1)

    def test_cancellation_and_unknown_id_are_quarantined(self):
        _, reference, _ = partition([row(), row('3', cdealType='O'), row('4', aptSeq='unknown')], policy(), items())
        self.assertEqual(len(reference), 1)

    def test_october_target_is_never_admitted(self):
        _, reference, _ = partition([row(), row('3', '2026-10-01')], policy(), items())
        self.assertEqual(len(reference), 1)

    def test_public_road_components_come_from_same_row(self):
        _, reference, summary = partition([row(), row('3', roadNmCd='')], policy(), items())
        self.assertEqual(reference[0]['public_road_code'], '431130000123')
        self.assertEqual(reference[1]['public_road_code'], '')
        self.assertEqual(summary['missing_public_road_rows'], 1)

    def test_invalid_reported_road_stops(self):
        with self.assertRaises(ValueError):
            partition([row(roadNmCd='bad')], policy(), items())

    def test_repeated_source_position_stops(self):
        with self.assertRaises(ValueError):
            partition([row(), row()], policy(), items())

    def test_nonintegral_floor_stops(self):
        with self.assertRaises(ValueError):
            partition([row(floor='10.5')], policy(), items())

    def test_empty_admission_stops(self):
        with self.assertRaises(ValueError):
            partition([row(identical_raw_row_flag='1')], policy(), items())

    def test_strict_30_day_boundary_and_inclusive_365_day_boundary(self):
        checks = dict(reference_start_inclusive='2025-10-01', reference_end_exclusive='2026-09-01')
        rows = [row(str(i + 2), day) for i, day in enumerate(
            ['2025-09-30', '2025-10-01', '2026-08-31', '2026-09-01'])]
        self.assertEqual([r['contract_date'] for r in window_rows(rows, checks)], ['2025-10-01', '2026-08-31'])


class BindingTests(unittest.TestCase):
    def test_old_version_wrong_digest_and_missing_pin_stop(self):
        manifest = {'input_version': 'new'}
        valid = dict(contract_id=CONTRACT, input_version='new', manifest_sha256='a' * 64)
        check_binding(manifest, 'a' * 64, valid)
        for changes in [{'input_version': 'split-residual-20261103-policy-20261102'},
                        {'manifest_sha256': 'b' * 64}, {'contract_id': 'other'}]:
            with self.assertRaises(ValueError):
                check_binding(manifest, 'a' * 64, dict(valid, **changes))
        with self.assertRaises(ValueError):
            check_binding(manifest, 'a' * 64, {})

    def test_unsafe_and_symlink_parent_paths_stop(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'link').symlink_to(root, target_is_directory=True)
            for path in ['../outside', '/tmp/outside', 'link/nested']:
                with self.assertRaises(ValueError):
                    safe_path(root, path)

    def test_failed_availability_does_not_return_rows_or_invent_zero(self):
        bundle = object.__new__(ModelDataBundle)
        class Review:
            def check(self, request):
                return {'input_checks_passed': False, 'own_trade_rows': None,
                        'blocking_reasons': ['dataset_selection_pending']}
        bundle.review = Review()
        # Deliberately no reference attribute: denied access must happen first.
        with self.assertRaises(InputUnavailable) as caught:
            bundle.reference_for({})
        self.assertIsNone(caught.exception.checks['own_trade_rows'])

    def test_synthetic_allowed_request_returns_only_strict_window(self):
        bundle = object.__new__(ModelDataBundle)
        class Review:
            def check(self, request):
                return {'input_checks_passed': True, 'reference_start_inclusive': '2025-10-01',
                        'reference_end_exclusive': '2026-09-01'}
        bundle.review = Review()
        _, bundle._reference, _ = partition([row(), row('3', '2026-09-01')], policy(), items())
        frame, _ = bundle.reference_for({})
        self.assertEqual(len(frame), 1)
        self.assertEqual(frame.iloc[0]['contract_date'].isoformat(), '2026-08-31T00:00:00')
        self.assertEqual(frame.iloc[0]['price_manwon'], 40000)

    def test_csv_is_deterministic_and_excludes_addresses(self):
        _, reference, _ = partition([row()], policy(), items())
        value = csv_bytes(reference)
        self.assertEqual(value, csv_bytes(copy.deepcopy(reference)))
        self.assertNotIn(b'roadNm,', value)
        self.assertNotIn(b'aptNm', value)

    def test_changed_csv_stops_even_if_manifest_hash_is_recomputed(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            dataset = 'a' * 32
            folder = root / '.work/versioned_model_data' / dataset
            folder.mkdir(parents=True)
            training, reference, summary = partition([row()], policy(), items())
            for name in ['training.csv', 'reference.csv']:
                (folder / name).write_bytes(csv_bytes(reference))
            (folder / 'training.csv').write_bytes(csv_bytes(reference).replace(b'40000', b'99999'))
            plan = {'input_version': 'new', 'reference': policy()['reference']}
            prepared = {'selection': None, 'available_from_date': '2026-11-04'}
            manifest = dict(contract_id=CONTRACT, dataset_id=dataset, input_version='new',
                reference=plan['reference'], mode='offline_preparation_only', model_fitted=False,
                serving_enabled=False, summary=summary, inputs_sha256={}, **prepared,
                files_sha256={name: sha256(folder / name) for name in ['training.csv', 'reference.csv']})
            (folder / 'manifest.json').write_text(json.dumps(manifest))
            digest = sha256(folder / 'manifest.json')
            (folder / 'COMMITTED.json').write_text(json.dumps({'manifest_sha256': digest}))
            with patch('versioned_model_data.source_context', return_value=(plan, prepared, None,
                       training, reference, summary, {})):
                with self.assertRaisesRegex(ValueError, 'rows differ'):
                    ModelDataBundle(dataset, dict(contract_id=CONTRACT, input_version='new', manifest_sha256=digest), root)


if __name__ == '__main__':
    unittest.main()
