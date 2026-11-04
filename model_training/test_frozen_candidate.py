import copy
from datetime import date
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import joblib
import numpy as np
import pandas as pd

from candidate_scope_policy import CandidateScopePolicy, file_digest
from compare_public_features import ROOT, TARGET
from frozen_candidate import (OUTPUT, PLAN, PLAN_LOCK, VERSION, ResearchCandidate, feature_frame, fit_split,
                               load_candidate, predict_prepared, runtime, verify_plan)
from segmented_trade_models import predict_bundle
from test_segmented_models import prepared_rows, trade
from train_frozen_candidate import source_data


class FrozenCandidateTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base_policy = CandidateScopePolicy()
        original = json.loads((ROOT / 'model_training/segmented_protocol_20261102.json').read_text())
        cls.small = {key: copy.deepcopy(original[key]) for key in
                     ('forest', 'history_features', 'peer_features', 'minimum_warm_training_rows')}
        cls.small['forest']['n_estimators'] = 2
        cls.small['minimum_warm_training_rows'] = 2

    def fitted(self):
        return fit_split(prepared_rows(), self.small)[0]

    def candidate(self, ambiguous=False):
        policy = copy.deepcopy(self.base_policy)
        identifier = '43113-1'; item = policy.items[identifier]
        reference = pd.DataFrame([trade('2026-06-0' + str(i + 1), i + 2, apt=identifier,
            road='431130000002' if ambiguous and i == 0 else '431130000001',
            dong=item['dong_code'], year=item['built_year']) for i in range(6)])
        policy.policy['source_eligible_reference_rows'] = 6
        policy.dates[identifier] = [day.date() for day in reference['contract_date']]
        bundle = self.fitted(); bundle['reference_rows'] = reference
        request = {'region_code': '43113', 'apartment_id': identifier, 'as_of_date': '2026-10-01',
                   'area': 80., 'floor': 10, 'built_year': item['built_year']}
        return ResearchCandidate(bundle, policy), request

    def test_saved_split_definition_matches_existing_baseline_for_both_routes(self):
        held = prepared_rows(2)
        held.loc[1, 'hist_complex_count'] = 0; held.loc[1, 'hist_complex_ppsm_median'] = np.nan
        original, _ = predict_bundle(prepared_rows(), held, self.small)
        np.testing.assert_array_equal(predict_prepared(self.fitted(), held.drop(columns=TARGET)), original['split_residual'])

    def test_joblib_roundtrip_preserves_exact_predictions(self):
        bundle = self.fitted(); held = prepared_rows(3).drop(columns=TARGET)
        held.loc[2, 'hist_complex_count'] = 0; held.loc[2, 'hist_complex_ppsm_median'] = np.nan
        before = predict_prepared(bundle, held)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'locally-created.joblib'; joblib.dump(bundle, path, compress=3)
            np.testing.assert_array_equal(before, predict_prepared(joblib.load(path), held))

    def test_query_targets_do_not_change_features_or_predictions(self):
        reference = pd.DataFrame([trade('2025-01-01', 2), trade('2025-02-01', 3),
                                  trade('2025-03-01', 4), trade('2025-04-01', 5)])
        query = pd.DataFrame([trade('2025-07-01', 100)])
        before = feature_frame(reference, query.drop(columns=TARGET), self.small)
        query[TARGET] = -999999
        after = feature_frame(reference, query, self.small).drop(columns=TARGET)
        pd.testing.assert_frame_equal(before, after)
        held = prepared_rows(2); original = predict_prepared(self.fitted(), held)
        held[TARGET] *= 999
        np.testing.assert_array_equal(original, predict_prepared(self.fitted(), held))

    def test_supported_request_only_returns_internal_research_prediction(self):
        candidate, request = self.candidate()
        result = candidate.predict_research([request])[0]
        self.assertGreater(result['research_prediction_manwon'], 0)
        self.assertFalse(result['candidate_price_available'])
        self.assertFalse(result['scope']['candidate_price_available'])
        self.assertEqual(result['road_lookup_status'], 'unique_past_code')

    def test_ambiguous_past_road_codes_use_missing_path(self):
        candidate, request = self.candidate(ambiguous=True)
        self.assertEqual(candidate.predict_research([request])[0]['road_lookup_status'], 'ambiguous_past_codes')

    def test_insufficient_history_does_not_use_cold_model_to_bypass_scope(self):
        candidate, request = self.candidate()
        candidate.policy.dates[request['apartment_id']] = [date(2026, 9, 15)] * 2
        with patch('frozen_candidate.predict_prepared') as predict:
            result = candidate.predict_research([request])[0]
        predict.assert_not_called()
        self.assertIsNone(result['research_prediction_manwon'])

    def test_conflict_stale_period_and_invalid_bounds_keep_price_absent(self):
        candidate, request = self.candidate()
        requests = [{**request, 'apartment_id': '43113-51', 'built_year': 1988},
                    {**request, 'as_of_date': '2026-11-15'}, {**request, 'area': 1000},
                    {**request, 'built_year': 1981}]
        with patch('frozen_candidate.predict_prepared') as predict:
            results = candidate.predict_research(requests)
        predict.assert_not_called()
        self.assertTrue(all(item['research_prediction_manwon'] is None for item in results))

    def test_client_cannot_supply_history_count_or_target(self):
        candidate, request = self.candidate()
        for field in ('own_trade_rows', TARGET):
            with self.assertRaises(ValueError): candidate.predict_research([{**request, field: 999}])

    def test_reference_and_policy_count_disagreement_fails_closed(self):
        candidate, request = self.candidate()
        candidate.policy.dates[request['apartment_id']].pop()
        with self.assertRaises(ValueError): candidate.predict_research([request])

    def test_artifact_with_conflicting_reference_id_is_rejected(self):
        candidate, _ = self.candidate()
        changed = copy.deepcopy(candidate.bundle)
        changed['reference_rows'].loc[0, 'aptSeq'] = '43113-51'
        with self.assertRaises(ValueError): ResearchCandidate(changed, candidate.policy)

    def test_october_source_rows_rejected_before_parsing_targets(self):
        with patch('train_frozen_candidate.read_rows', return_value=[{'contract_date': '2026-10-01'}]), \
             patch('train_frozen_candidate.validate_trades') as validate:
            with self.assertRaises(ValueError): source_data(ROOT, self.base_policy)
        validate.assert_not_called()

    def test_corrupted_artifact_rejected_before_joblib_load(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); output = root / OUTPUT; output.mkdir(parents=True)
            plan = root / PLAN; plan.parent.mkdir(parents=True); plan.write_text('{}')
            (output / 'candidate.joblib').write_bytes(b'not-a-model')
            metadata = {'artifact_version': VERSION, 'runtime': runtime(), 'plan_sha256': file_digest(plan),
                        'serving_prices_enabled': False, 'final_evaluation_complete': False,
                        'bundle_sha256': '0' * 64}
            (output / 'metadata.json').write_text(json.dumps(metadata))
            with patch('frozen_candidate.verify_plan', return_value=({}, None)), patch('frozen_candidate.joblib.load') as load:
                with self.assertRaises(ValueError): load_candidate(root)
            load.assert_not_called()

    def test_changed_training_plan_rejected_before_policy_or_model_loading(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            for name in (PLAN, PLAN_LOCK):
                target = root / name; target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes((ROOT / name).read_bytes())
            plan = root / PLAN; plan.write_bytes(plan.read_bytes() + b' ')
            with patch('frozen_candidate.CandidateScopePolicy') as policy:
                with self.assertRaises(ValueError): verify_plan(root)
            policy.assert_not_called()


if __name__ == '__main__': unittest.main()
