"""Synthetic provenance, paired ablation and end-to-end persistence checks."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from compare_spatial_models import (BUS, MODE, SCHOOL, SPATIAL_FEATURES, VARIANTS,
    attach_spatial, checked_metrics, common_support, fit_variants, load_spatial,
    predict_variants, readiness, run, spatial_index)
from frozen_candidate import feature_frame, fit_split
from audit_spatial_comparison import audit
from prepare_spatial_comparison import prepare, verified_stops
from test_segmented_models import prepared_rows, trade
from versioned_model_data import sha256

ROOT = Path(__file__).resolve().parents[1]


def location(apt='43113-1', year=2000, distance=400):
    value = {'sggCd': '43113', 'aptSeq': apt, 'built_year': str(year)}
    for kind in ('elem', 'middle', 'high', 'bus'):
        value.update({f'loc_{kind}_nearest_straight_m': str(distance),
                      f'loc_{kind}_count_500m': '1', f'loc_{kind}_count_1000m': '2'})
    return value


def source_files(folder, rows):
    source = folder / 'spatial.csv'
    pd.DataFrame(rows).to_csv(source, index=False)
    source.chmod(0o600)
    metadata = {'terms_reviewed': True, 'local_processing_allowed': True,
        'storage_allowed': True, 'terms_reference': 'Synthetic local fixture',
        'external_upload_allowed': False, 'private_data_root': str(folder),
        'study_mode': MODE, 'snapshot_date': '2026-10-29',
        'historical_availability_verified': False, 'local_research_training_allowed': True,
        'spatial_csv_sha256': sha256(source),
        'source_urls': ['https://example.invalid/schools', 'https://example.invalid/bus']}
    manifest = folder / 'source.json'
    manifest.write_text(json.dumps(metadata)); manifest.chmod(0o600)
    return source, manifest, metadata


class SpatialComparisonTests(unittest.TestCase):
    def protocol(self):
        value = json.loads((ROOT / 'model_training/reviewed_candidate_plan_20261103.json').read_text())['model']
        value['forest']['n_estimators'] = 2
        return value

    def test_missing_inputs_never_train_or_report_performance(self):
        with patch('compare_spatial_models.fit_variants') as fit:
            status = readiness()
            self.assertFalse(status['ready'])
            self.assertFalse(status['model_fitted'])
            self.assertFalse(status['performance_computed'])
            with self.assertRaises(ValueError): run(None, None, Path('/unused'))
            fit.assert_not_called()

    def test_existing_files_are_not_ready_without_provenance(self):
        with tempfile.TemporaryDirectory() as text:
            folder = Path(text)
            source, manifest, metadata = source_files(folder, [location()])
            self.assertTrue(readiness(source, manifest)['ready'])
            metadata['local_research_training_allowed'] = False
            manifest.write_text(json.dumps(metadata))
            self.assertFalse(readiness(source, manifest)['ready'])

    def test_tampering_history_claims_and_future_snapshot_fail_before_fit(self):
        with tempfile.TemporaryDirectory() as text:
            folder = Path(text)
            source, manifest, metadata = source_files(folder, [location()])
            for change in [{'historical_availability_verified': True},
                           {'snapshot_date': '2099-01-01'}, {'external_upload_allowed': True},
                           {'spatial_csv_sha256': '0' * 64}]:
                manifest.write_text(json.dumps({**metadata, **change}))
                with self.subTest(change=change), self.assertRaises(ValueError):
                    load_spatial(source, manifest)

    def test_private_output_cannot_escape_to_the_checkout(self):
        with tempfile.TemporaryDirectory() as text:
            source, manifest, metadata = source_files(Path(text), [location()])
            with self.assertRaises(ValueError): run(source, manifest, ROOT / 'outputs/spatial-fixture')

    def test_duplicate_transactions_do_not_duplicate_mapping_or_predictions(self):
        index = spatial_index(pd.DataFrame([location(), location()]))
        self.assertEqual(len(index), 1)
        frame = pd.DataFrame([{'sggCd': '43113', 'aptSeq': '43113-1', 'built_year': 2000,
                               'source_csv_row': str(i)} for i in [3, 7]])
        joined = attach_spatial(frame, index)
        self.assertEqual(joined.source_csv_row.tolist(), ['3', '7'])
        self.assertEqual(len(joined), len(frame))

    def test_ambiguous_location_is_excluded_not_averaged(self):
        index = spatial_index(pd.DataFrame([location(), location(distance=450), location('43113-2')]))
        self.assertEqual(index.aptSeq.tolist(), ['43113-2'])
        self.assertEqual(index.attrs['source_summary']['ambiguous_apartment_years_excluded'], 1)

    def test_year_identity_and_missing_values_are_not_filled_from_other_groups(self):
        index = spatial_index(pd.DataFrame([location()]))
        frame = pd.DataFrame([{'sggCd': '43113', 'aptSeq': '43113-1', 'built_year': 2001,
                               'source_csv_row': '1'}])
        joined = attach_spatial(frame, index)
        self.assertTrue(joined[list(SPATIAL_FEATURES)].isna().all().all())

    def test_incomplete_nonfinite_negative_and_inconsistent_features_are_rejected(self):
        for change in [{'loc_bus_count_500m': ''}, {'loc_bus_nearest_straight_m': 'inf'},
                       {'loc_bus_count_500m': '-1'}, {'loc_bus_count_500m': '1.5'},
                       {'loc_bus_count_500m': '3'}, {'loc_bus_nearest_straight_m': '1200'}]:
            with self.subTest(change=change), self.assertRaises(ValueError):
                spatial_index(pd.DataFrame([{**location(), **change}]))

    def test_common_support_requires_both_feature_families_and_own_history(self):
        frame = prepared_rows(4)
        for name in SPATIAL_FEATURES: frame[name] = 1.
        frame.loc[1, BUS[0]] = np.nan
        frame.loc[2, SCHOOL[0]] = np.nan
        frame.loc[3, 'hist_complex_count'] = 2
        self.assertEqual(common_support(frame).tolist(), [True, False, False, False])

    def test_price_free_queries_and_exact_feature_ablation(self):
        frame = prepared_rows(40)
        for name in SPATIAL_FEATURES: frame[name] = 1.
        models = fit_variants(frame, self.protocol()['forest'], 30)
        for name, extra in VARIANTS.items():
            self.assertEqual(set(models[name]['numeric']) & set(SPATIAL_FEATURES), set(extra))
        query = frame.drop(columns='price_manwon')
        predictions = predict_variants(models, query)
        changed = query.copy(); changed['unrelated_target_copy'] = 999999
        for name, values in predict_variants(models, changed).items():
            np.testing.assert_array_equal(values, predictions[name])
        with self.assertRaises(ValueError): predict_variants(models, frame)

    def test_independent_metrics_and_zero_error(self):
        result = checked_metrics([100., 200.], [110., 180.])
        self.assertEqual(result['within_10_percent_count'], 2)
        self.assertEqual(result['mae_manwon'], 15.)
        self.assertEqual(checked_metrics([100., 200.], [100., 200.])['mae_manwon'], 0.)

    def test_bus_pages_must_match_hash_counts_and_saved_rows(self):
        with tempfile.TemporaryDirectory() as text:
            folder = Path(text); city = folder / 'city'; city.mkdir()
            stop = {'nodeid': 'synthetic-stop', 'gpslong': '127.4', 'gpslati': '36.6'}
            page = city / 'page1.json'
            page.write_text(json.dumps({'response': {'header': {'resultCode': '00'},
                'body': {'pageNo': 1, 'numOfRows': 1000, 'totalCount': 1, 'items': {'item': [stop]}}}}))
            rows_path = city / 'stops.json'; rows_path.write_text(json.dumps([stop]))
            manifest = {'source_url': 'https://www.data.go.kr/data/15098534/openapi.do',
                'crs': 'EPSG:4326', 'historical_availability_verified': False,
                'apartment_coordinates_sent': False, 'pages': 1, 'rows': 1, 'totalCount': 1,
                'retrieved_at': '2026-11-06T10:00:00+09:00', 'city_name': 'synthetic-city',
                'files': [{'name': 'page1.json', 'sha256': sha256(page)}]}
            (city / 'manifest.json').write_text(json.dumps(manifest))
            self.assertEqual(verified_stops(folder)[0], [stop])
            rows_path.write_text(json.dumps([{**stop, 'gpslong': '128.0'}]))
            with self.assertRaises(ValueError): verified_stops(folder)
            rows_path.write_text(json.dumps([stop])); page.write_text('{}')
            with self.assertRaises(ValueError): verified_stops(folder)

    def test_preparation_does_not_silently_expand_an_old_processing_scope(self):
        with self.assertRaises(ValueError):
            prepare(Path('/unused'), Path('/unused'), Path('/unused'), Path('/unused'), Path('/unused'))

    def test_full_synthetic_fit_reload_pairing_and_existing_file_preservation(self):
        protocol = self.protocol()
        rows = []
        for i, day in enumerate(pd.date_range('2024-01-01', '2026-09-01', freq='MS')):
            for j in range(4):
                value = trade(day, i * 4 + j + 1, apt='43113-' + str(j + 1), unit=100 + j * 20 + i)
                value['source_month'] = day.strftime('%Y%m'); rows.append(value)
        reference = pd.DataFrame(rows)
        training = reference.loc[reference.contract_date.lt('2026-09-01')].reset_index(drop=True)
        features = feature_frame(training, training, protocol)
        bundle, _ = fit_split(features, protocol)
        data = SimpleNamespace(offline_training_inputs=lambda: (training.copy(), training.copy()),
                               _reference=reference, frame=lambda x: x.copy())
        candidate = SimpleNamespace(bundle=bundle, data=data, plan={'model': protocol})
        with tempfile.TemporaryDirectory() as text:
            folder = Path(text); root = folder / 'repo'; root.mkdir()
            (root / 'model_training').mkdir(); (root / 'reports/reviewed_candidate_20261103').mkdir(parents=True)
            original = root / 'existing.bin'; original.write_bytes(b'preserve-this-model')
            (root / 'model_training/reviewed_diagnostic_plan_20261103.json').write_text(json.dumps({
                'protected_files_sha256': {'existing.bin': sha256(original)}}))
            (root / 'model_training/reviewed_candidate_plan_20261103.json').write_text(json.dumps({'model': protocol}))
            (root / 'model_training/compare_spatial_models.py').write_bytes(
                (ROOT / 'model_training/compare_spatial_models.py').read_bytes())
            (root / 'reports/reviewed_candidate_20261103/training_validation.json').write_text(json.dumps({
                'bundle_sha256': 'synthetic-model-digest'}))
            source, manifest, _ = source_files(folder, [location('43113-' + str(i + 1)) for i in range(4)])
            with patch('compare_spatial_models.load_candidate', return_value=(candidate, {})):
                result = run(source, manifest, folder / 'results', root)
                self.assertEqual(result['common_target_rows'], 4)
                self.assertEqual({s['rows'] for s in result['scores'].values()}, {4})
                self.assertTrue(result['serialization_exact_match'])
                self.assertFalse(result['serving_changed'])
                self.assertFalse(result['historical_availability_verified'])
                self.assertEqual(original.read_bytes(), b'preserve-this-model')
                self.assertTrue((folder / 'results/COMMITTED.json').is_file())
                with patch('audit_spatial_comparison.load_candidate', return_value=(candidate, {})), \
                     patch('audit_spatial_comparison.verify_forecasts', return_value=(None, {'registered_requests': 2}, [{}, {}])):
                    checked = audit(folder / 'results', source, manifest, root)
                    self.assertEqual(checked['direct_pipeline_predictions_checked'], 16)
                    self.assertEqual(checked['existing_forward_forecasts_preserved'], 2)
                    self.assertTrue(checked['all_comparisons_match'])
                with (folder / 'results/candidates.joblib').open('ab') as stream:
                    stream.write(b'tampered')
                with patch('audit_spatial_comparison.joblib.load') as unsafe_load:
                    with self.assertRaises(ValueError): audit(folder / 'results', source, manifest, root)
                    unsafe_load.assert_not_called()
                with self.assertRaises(FileExistsError): run(source, manifest, folder / 'results', root)


if __name__ == '__main__':
    unittest.main()
