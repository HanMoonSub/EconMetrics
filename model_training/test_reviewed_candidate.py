"""Synthetic persistence, binding and guarded inference checks."""
import copy
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import joblib
import numpy as np
import pandas as pd

from frozen_candidate import fit_split, predict_prepared, runtime
from reviewed_candidate import (VERSION, PLAN, LOCK, OUTPUT, ReviewedCandidate,
    fixture_features, fingerprint, load_candidate, validate_metadata, verify_plan, train)
from test_segmented_models import prepared_rows, trade
from versioned_model_data import InputUnavailable, sha256


class ReviewedCandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(__file__).resolve().parents[1]
        original = json.loads((root / 'model_training/frozen_candidate_plan_20261103.json').read_text())
        cls.protocol = copy.deepcopy(original['model'])
        cls.protocol['forest']['n_estimators'] = 2
        cls.protocol['minimum_warm_training_rows'] = 2

    def fitted(self):
        features = prepared_rows(80)
        features.loc[40:, 'hist_complex_count'] = 0
        features.loc[40:, 'hist_complex_ppsm_median'] = np.nan
        bundle, _ = fit_split(features, self.protocol)
        return features, bundle

    def candidate(self, codes=None, count=3):
        refs = pd.DataFrame([trade('2026-06-0' + str(i + 1), i + 2, apt='self') for i in range(3)])
        if codes is not None:
            refs['public_road_code'] = codes
        checks = {'input_checks_passed': True, 'own_trade_rows': count, 'minimum_own_rows': 3}
        data = SimpleNamespace(reference_for=lambda request: (refs, checks),
            review=SimpleNamespace(items={'self': {'dong_code': 'synthetic-dong'}}))
        _, bundle = self.fitted()
        candidate = ReviewedCandidate(bundle, data, {'model': self.protocol})
        request = dict(region_code='43113', apartment_id='self', as_of_date='2026-08-01',
                       area=80., floor=10, built_year=2000)
        return candidate, request

    def test_fixture_has_exactly_32_of_each_route_and_no_query_targets(self):
        features, bundle = self.fitted()
        fixture = fixture_features(features, bundle['fallback_ppsm'], 3)
        self.assertEqual(len(fixture), 64)
        self.assertEqual(int(fixture.hist_complex_count.ge(3).sum()), 32)
        self.assertNotIn('price_manwon', fixture)
        pd.testing.assert_frame_equal(features, self.fitted()[0])

    def test_missing_fixture_route_stops(self):
        with self.assertRaises(ValueError):
            fixture_features(prepared_rows(64), 100., 3)

    def test_both_routes_survive_local_joblib_roundtrip_exactly(self):
        features, bundle = self.fitted()
        fixture = fixture_features(features, bundle['fallback_ppsm'], 3)
        before = predict_prepared(bundle, fixture)
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / 'own-model.joblib'
            joblib.dump(bundle, path, compress=3)
            after = predict_prepared(joblib.load(path), fixture)
        np.testing.assert_array_equal(before, after)
        self.assertEqual(fingerprint(before), fingerprint(after))

    def test_query_targets_never_change_internal_prediction(self):
        features, bundle = self.fitted()
        fixture = fixture_features(features, bundle['fallback_ppsm'], 3)
        before = predict_prepared(bundle, fixture)
        fixture['price_manwon'] = -999999
        np.testing.assert_array_equal(before, predict_prepared(bundle, fixture))

    def test_availability_failure_precedes_feature_or_model_calls(self):
        def denied(request):
            raise InputUnavailable({'own_trade_rows': None, 'input_checks_passed': False})
        candidate = ReviewedCandidate({}, SimpleNamespace(reference_for=denied), {})
        with patch('reviewed_candidate.feature_frame') as feature, patch('reviewed_candidate.predict_prepared') as predict:
            with self.assertRaises(InputUnavailable):
                candidate.predict_research({})
        feature.assert_not_called(); predict.assert_not_called()

    def test_support_disagreement_or_two_rows_never_calls_model(self):
        for count in [2, 4]:
            candidate, request = self.candidate(count=count)
            with patch('reviewed_candidate.predict_prepared') as predict:
                with self.assertRaises(ValueError): candidate.predict_research(request)
            predict.assert_not_called()

    def test_research_only_response_stays_disabled_for_serving(self):
        candidate, request = self.candidate()
        result = candidate.predict_research(request)
        self.assertGreater(result['research_prediction_manwon'], 0)
        self.assertFalse(result['candidate_price_available'])
        self.assertFalse(result['serving_approved'])
        self.assertEqual(result['artifact_version'], VERSION)

    def test_ambiguous_and_missing_past_road_codes_preserve_missing_path(self):
        for codes, expected in [(['431130000001','431130000002','431130000001'], 'ambiguous_past_codes'),
                                (['','',''], 'missing_past_code')]:
            candidate, request = self.candidate(codes=codes)
            self.assertEqual(candidate.predict_research(request)['road_lookup_status'], expected)

    def metadata_fixture(self, root):
        output = root / OUTPUT; output.mkdir(parents=True)
        plan_path = root / PLAN; plan_path.parent.mkdir(parents=True); plan_path.write_text('{}')
        path = output / 'candidate.joblib'; path.write_bytes(b'locally-created-test-payload')
        plan = {'consumer_binding': {'input_version': 'test'}, 'data_files_sha256': {},
                'input_summary': {'training_rows': 80, 'reference_rows': 90},
                'model': self.protocol}
        metadata = {'artifact_version': VERSION, 'runtime': runtime(), 'plan_sha256': sha256(plan_path),
                    'bundle_sha256': sha256(path), 'consumer_binding': plan['consumer_binding'],
                    'data_files_sha256': {}, 'serving_enabled': False, 'final_evaluation_complete': False,
                    'actual_october_targets_read': False, 'new_accuracy_metrics_computed': False,
                    'training_rows': 80, 'reference_rows': 90, 'training_feature_reference_rows': 80,
                    'warm_training_rows': 40, 'serialization_fixture_rows': 64}
        self.save_metadata(output, metadata)
        return output, plan, metadata

    def save_metadata(self, output, metadata):
        (output / 'metadata.json').write_text(json.dumps(metadata))
        (output / 'COMMITTED.json').write_text(json.dumps({'metadata_sha256': sha256(output / 'metadata.json')}))

    def test_corrupt_or_unpinned_weights_rejected_before_deserialization(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); output, plan, metadata = self.metadata_fixture(root)
            for expected in ['0'*64, metadata['bundle_sha256']]:
                if expected == metadata['bundle_sha256']:
                    (output / 'candidate.joblib').write_bytes(b'changed')
                with patch('reviewed_candidate.verify_plan', return_value=(plan, None)), patch('reviewed_candidate.joblib.load') as load:
                    with self.assertRaises(ValueError): load_candidate(expected, root)
                load.assert_not_called()

    def test_metadata_runtime_input_or_row_count_changes_stop(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); output, plan, metadata = self.metadata_fixture(root)
            validate_metadata(root, plan, metadata['bundle_sha256'])
            for changes in [{'runtime': {}}, {'consumer_binding': {}}, {'training_rows': 81},
                            {'training_feature_reference_rows': 90}, {'reference_rows': 91},
                            {'serving_enabled': True}, {'serialization_fixture_rows': 1}]:
                self.save_metadata(output, dict(metadata, **changes))
                with self.assertRaises(ValueError):
                    validate_metadata(root, plan, metadata['bundle_sha256'])

    def test_incomplete_marker_stops_before_loading(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); output, plan, metadata = self.metadata_fixture(root)
            (output / 'COMMITTED.json').unlink()
            with patch('reviewed_candidate.verify_plan', return_value=(plan, None)), patch('reviewed_candidate.joblib.load') as load:
                with self.assertRaises(OSError): load_candidate(metadata['bundle_sha256'], root)
            load.assert_not_called()

    def test_changed_plan_stops_before_data_or_model_loading(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in (PLAN, LOCK):
                path = root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_text('{}')
            with patch('reviewed_candidate.ModelDataBundle') as data, patch('reviewed_candidate.joblib.load') as load:
                with self.assertRaises(ValueError): verify_plan(root)
            data.assert_not_called(); load.assert_not_called()

    def test_existing_artifact_cannot_be_overwritten_or_refitted(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp); (root / OUTPUT).mkdir(parents=True)
            with patch('reviewed_candidate.verify_plan', return_value=({}, None)), patch('reviewed_candidate.fit_split') as fit:
                with self.assertRaises(FileExistsError): train(root)
            fit.assert_not_called()

    def test_invalid_reconstruction_fingerprint_stops(self):
        for values in [[0], [-1], [np.nan], [np.inf]]:
            with self.assertRaises(ValueError): fingerprint(values)


if __name__ == '__main__':
    unittest.main()
