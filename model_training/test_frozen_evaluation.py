"""Synthetic tests for reserved-date and identifier-disjoint evaluation guards."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import pandas as pd

from compare_public_features import ROOT, TARGET
from evaluate_frozen_candidate import (INPUTS, PROTOCOL, REPORT, comparison_checks,
    fit_predictions, group_number, relative_check, run, stress_evaluation,
    stress_partitions, temporal_evaluation, temporal_partition, validate_protocol, verify_inputs)


def synthetic_data(protocol):
    spec = protocol['group_stress']
    buckets = {group: [] for group in range(spec['groups'])}
    for index in range(1000):
        name = f'synthetic-complex-{index}'
        group = group_number(name, spec['seed'], spec['groups'])
        if len(buckets[group]) < 2:
            buckets[group].append(name)
        if all(len(values) == 2 for values in buckets.values()):
            break
    identifiers = [value for values in buckets.values() for value in values]
    days = ['2024-01-10', '2024-11-10', '2025-05-10', '2025-12-01', '2025-12-02',
            '2026-01-15', '2026-05-31', '2026-06-01', '2026-06-15',
            '2026-07-01', '2026-08-15', '2026-09-15', '2026-10-01']
    rows = []
    for day_index, day in enumerate(days):
        for index, identifier in enumerate(identifiers):
            rows.append({'source_csv_row': str(len(rows) + 2), 'contract_date': pd.Timestamp(day),
                         'aptSeq': identifier, 'area': 70. + index, 'floor': 5 + index,
                         'built_year': 1990 + index, TARGET: 20000. + index * 1000 + day_index * 100,
                         'base_rate_pct': 3.5 if day < '2025-05-30' else 2.5,
                         'dong_code': 'synthetic-dong-' + str(index % 3)})
    return pd.DataFrame(rows)


class FrozenEvaluationTests(unittest.TestCase):
    def setUp(self):
        self.protocol = json.loads((ROOT / PROTOCOL).read_text())
        self.protocol['forest']['n_estimators'] = 2
        self.data = synthetic_data(self.protocol)

    def test_protocol_blocks_candidate_changes_unsafe_paths_and_serving_changes(self):
        for field, value in [('region_code', '00000'), ('selected_candidate', 'rate'), ('controls', ['baseline']),
                             ('serialize_models', True), ('change_serving_model', True),
                             ('write_per_trade_predictions', True), ('inputs_sha256', {'unexpected': 'synthetic'})]:
            with self.subTest(field=field), self.assertRaises(ValueError):
                validate_protocol({**self.protocol, field: value})
        invalid = copy.deepcopy(self.protocol)
        invalid['group_stress']['evaluation_end_exclusive'] = '2026-08-01'
        with self.assertRaises(ValueError):
            validate_protocol(invalid)

    def test_source_hashes_must_still_match_the_frozen_protocol(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder); protocol = copy.deepcopy(self.protocol)
            for name in INPUTS:
                path = root / name; path.parent.mkdir(parents=True, exist_ok=True); path.write_bytes(b'synthetic')
                protocol['inputs_sha256'][name] = hashlib.sha256(path.read_bytes()).hexdigest()
            verify_inputs(root, protocol)
            (root / sorted(INPUTS)[0]).write_bytes(b'changed')
            with self.assertRaises(ValueError):
                verify_inputs(root, protocol)

    def test_temporal_boundary_keeps_reporting_gap_and_reserved_rows_separate(self):
        train, evaluation = temporal_partition(self.data, self.protocol['temporal'])
        self.assertEqual(train['contract_date'].max(), pd.Timestamp('2026-05-31'))
        self.assertEqual(evaluation['contract_date'].min(), pd.Timestamp('2026-07-01'))
        self.assertTrue(evaluation['contract_date'].lt('2026-10-01').all())
        self.assertFalse(set(train['source_csv_row']) & set(evaluation['source_csv_row']))
        self.assertFalse(train['contract_date'].ge('2026-06-01').any())

    def test_hash_assignment_is_stable_and_independent_of_row_order_or_targets(self):
        spec = self.protocol['group_stress']
        forward = {value: group_number(value, spec['seed'], spec['groups']) for value in self.data['aptSeq']}
        backward = {value: group_number(value, spec['seed'], spec['groups'])
                    for value in self.data.sample(frac=1, random_state=7)['aptSeq']}
        self.assertEqual(forward, backward)
        self.assertEqual(set(forward.values()), set(range(5)))

    def test_stress_training_never_contains_the_evaluation_complex_even_in_earlier_years(self):
        seen = set()
        for group, train, evaluation in stress_partitions(self.data, self.protocol['group_stress']):
            self.assertFalse(set(train['aptSeq']) & set(evaluation['aptSeq']))
            self.assertLess(train['contract_date'].max(), pd.Timestamp('2025-12-02'))
            self.assertTrue(evaluation['contract_date'].lt('2026-07-01').all())
            self.assertFalse(seen & set(evaluation['source_csv_row']))
            seen.update(evaluation['source_csv_row'])
        _, full = temporal_partition(self.data, self.protocol['group_stress'])
        self.assertEqual(seen, set(full['source_csv_row']))

    def test_actual_estimator_predictions_ignore_evaluation_targets_and_identifiers(self):
        train, evaluation = temporal_partition(self.data, self.protocol['temporal'])
        prediction = fit_predictions(train, evaluation, 'dong_rate', self.protocol['forest'])
        changed = evaluation.copy(); changed[TARGET] = 999999999; changed['aptSeq'] = 'synthetic-changed'
        np.testing.assert_array_equal(prediction, fit_predictions(train, changed, 'dong_rate', self.protocol['forest']))

    def test_temporal_evaluation_never_fits_on_evaluation_labels(self):
        observed = []
        def predictor(train, evaluation, candidate, parameters):
            observed.append(train[['source_csv_row', TARGET]].copy())
            return np.full(len(evaluation), train[TARGET].mean())
        with patch('evaluate_frozen_candidate.fit_predictions', side_effect=predictor):
            first = temporal_evaluation(self.data, self.protocol)
            changed = self.data.copy(); changed.loc[changed['contract_date'].ge('2026-07-01'), TARGET] *= 10
            second = temporal_evaluation(changed, self.protocol)
        for before, after in zip(observed[:3], observed[3:]):
            pd.testing.assert_frame_equal(before, after)
        self.assertNotEqual(first['results']['dong_rate']['overall'], second['results']['dong_rate']['overall'])
        self.assertEqual(set(first['results']['dong_rate']['months']), {'2026-07', '2026-08', '2026-09'})

    def test_group_stress_does_not_use_any_reserved_rows_or_targets(self):
        first = stress_evaluation(self.data, self.protocol)
        changed = self.data.copy(); changed.loc[changed['contract_date'].ge('2026-07-01'), TARGET] *= 100
        second = stress_evaluation(changed, self.protocol)
        self.assertEqual(first, second)
        self.assertTrue(first['each_evaluation_row_scored_once'])
        self.assertTrue(all(fold['complex_id_overlap'] == 0 for fold in first['folds']))

    def test_perfect_control_error_cannot_be_divided_by_zero_or_claimed_as_improvement(self):
        values = {'mae_manwon': 0, 'within_10_percent_rate': 1.0}
        result = relative_check(values, values, self.protocol['comparison_rule'])
        self.assertIsNone(result['relative_mae_reduction'])
        self.assertFalse(result['passes_pooled_relative_check'])

    def test_existing_evaluation_is_read_only_and_not_silently_retested(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / REPORT / 'validation.json'
            path.parent.mkdir(parents=True); path.write_text('{"synthetic":"original"}')
            with patch('evaluate_frozen_candidate.fit_predictions') as fit, self.assertRaises(ValueError):
                run(folder)
            fit.assert_not_called()
            self.assertEqual(path.read_text(), '{"synthetic":"original"}')


if __name__ == '__main__':
    unittest.main()
