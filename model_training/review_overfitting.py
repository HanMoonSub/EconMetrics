"""Diagnostic only: one previously inspected temporal fold, no model selection."""
import json
from pathlib import Path

import numpy as np

from candidate_scope_policy import file_digest
from compare_public_features import ROOT, TARGET, metrics
from compare_segmented_models import attach_roads
from compare_context_features import development_data
from frozen_candidate import feature_frame, fit_split, predict_prepared, verify_plan
from prepare_history_dataset import OUTPUT
from prepare_public_road_attributes import ROAD_FILE
from compare_public_features import read_rows

REPORT = 'reports/frozen_candidate_20261103/overfitting_validation.json'
PRIOR = 'reports/context_comparison_20261103/validation.json'
STRESS = 'reports/segmented_model_20261102/validation.json'


def group_metrics(actual, prediction, features, training):
    supported = features['hist_complex_count'].ge(3).to_numpy()
    within = np.ones(len(features), dtype=bool)
    for key in ('area', 'floor', 'built_year'):
        within &= features[key].between(training[key].min(), training[key].max()).to_numpy()
    return {name: metrics(actual[mask], prediction[mask]) if mask.any() else None
            for name, mask in (('supported_history', supported), ('unsupported_history', ~supported),
                               ('supported_and_within_training_bounds', supported & within))}


def run(root=ROOT):
    root = Path(root)
    if (root / REPORT).exists():
        raise ValueError('Read recorded diagnostic; no repeated score tuning')
    plan, _ = verify_plan(root)
    protocol = json.loads((root / 'model_training/context_feature_protocol_20261103.json').read_text())
    source = read_rows(root / OUTPUT)
    data, reserved, excluded = development_data(source, protocol)
    data = attach_roads(data, read_rows(root / ROAD_FILE), [row['source_csv_row'] for row in source])
    training = data[data['contract_date'].lt('2026-04-01')].copy()
    held = data[data['contract_date'].ge('2026-05-01') & data['contract_date'].lt('2026-07-01')].copy()
    train_features = feature_frame(training, training, plan['model'])
    bundle, _ = fit_split(train_features, plan['model'])
    held_features = feature_frame(training, held.drop(columns=TARGET), plan['model'])
    train_prediction = predict_prepared(bundle, train_features.drop(columns=TARGET))
    held_prediction = predict_prepared(bundle, held_features)
    train = metrics(training[TARGET], train_prediction)
    validation = metrics(held[TARGET], held_prediction)
    prior = json.loads((root / PRIOR).read_text())
    expected = prior['temporal']['results']['split_residual']['folds'][-1]
    if (validation['rows'] != expected['rows']
            or abs(validation['mae_manwon'] - expected['mae_manwon']) > 1e-9
            or validation['within_10_percent_count'] != expected['within_10_percent_count']):
        raise ValueError('Split-model implementation failed to reproduce recorded temporal fold')
    stress = json.loads((root / STRESS).read_text())['group_stress']['results']['split_residual']['pooled']
    groups_train = group_metrics(training[TARGET].to_numpy(), train_prediction, train_features, training)
    groups_held = group_metrics(held[TARGET].to_numpy(), held_prediction, held_features, training)
    folds = prior['temporal']['results']['split_residual']['folds']
    report = {
        'purpose': 'development_generalization_diagnostic_not_new_final_evaluation',
        'partition': {'training_end_exclusive': '2026-04-01', 'validation_start': '2026-05-01',
                      'validation_end_exclusive': '2026-07-01', 'training_gap_days': 30},
        'train_in_sample': train, 'temporal_validation': validation,
        'train_groups': groups_train, 'validation_groups': groups_held,
        'validation_to_train_mae_ratio': validation['mae_manwon'] / train['mae_manwon'],
        'within_10_train_minus_validation_percentage_points':
            100 * (train['within_10_percent_rate'] - validation['within_10_percent_rate']),
        'recorded_validation_fold_reproduced': True,
        'prior_development_window_within_10_min': min(f['within_10_percent_rate'] for f in folds),
        'prior_development_window_within_10_max': max(f['within_10_percent_rate'] for f in folds),
        'prior_identifier_disjoint_stress': {**stress,
            'newly_executed': False, 'source': STRESS,
            'cohort_note': 'Earlier all-ID diagnostic, before the current excluded-ID scope; not a paired current-cohort result.'},
        'july_september_rows_not_fitted_referenced_or_scored': reserved,
        'identity_conflict_rows_excluded': excluded,
        'diagnostic_models_saved': False, 'hyperparameters_changed': False,
        'october_targets_read': False, 'restricted_inputs_read': False,
        'overfitting_ruled_out': False, 'generalization_risk_requires_unseen_future_test': True,
        'inputs_sha256': {name: file_digest(root / name) for name in (PRIOR, STRESS, OUTPUT)},
        'limits': ['In-sample and future cohorts differ; the error gap alone cannot separate overfitting, market change and composition shift.',
                   'One selected, previously inspected fold is diagnostic, not a full learning curve or independent final test.',
                   'Repeated development comparisons can overfit model selection; do not tune this diagnostic or reuse October after inspection.',
                   'Prior ID-disjoint results are evidence of cold-ID limitations, not proof of the cause.',
                   'Minimum leaf size and temporal/history controls reduce some risks but do not prove absence of overfitting.']}
    verify_plan(root)
    output = root / REPORT
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + '\n')
    print(json.dumps({'training': train, 'validation': validation,
                      'mae_ratio': report['validation_to_train_mae_ratio'],
                      'recorded_fold_reproduced': True}))
    return report


if __name__ == '__main__':
    try:
        run()
    except (ValueError, KeyError, OSError):
        raise SystemExit('Overfitting diagnostic stopped; source rows withheld.') from None
